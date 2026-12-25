#include "update.h"

#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusPendingCallWatcher>
#include <QDBusPendingReply>
#include <QDBusVariant>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QLocale>
#include <QStringList>
#include <QTimer>

#include <sys/stat.h>

namespace {
QJsonObject readObject(const QString &path)
{
    QFile file(path);
    if (file.open(QIODevice::ReadOnly)) {
        return QJsonDocument::fromJson(file.readAll()).object();
    }
    return {};
}

QJsonObject readNexosInput()
{
    const auto lock = readObject(QStringLiteral("/etc/nixos/flake.lock"));
    const auto nodes = lock.value(QStringLiteral("nodes")).toObject();
    const auto root = nodes.value(lock.value(QStringLiteral("root")).toString()).toObject();
    const auto input = root.value(QStringLiteral("inputs")).toObject().value(QStringLiteral("nexos")).toString();
    return nodes.value(input).toObject();
}

bool protectedPath(const QFileInfo &info, bool directory)
{
    return !info.isSymLink() && info.ownerId() == 0
        && (directory ? info.isDir() : info.isFile())
        && !(info.permissions() & (QFileDevice::WriteGroup | QFileDevice::WriteOther));
}

bool liveProgressProcess(int pid, const QString &startTicks)
{
    const auto path = QStringLiteral("/proc/%1/stat").arg(pid);
    if (startTicks.isEmpty() || QFileInfo(path).ownerId() != 0) {
        return false;
    }
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly)) {
        return false;
    }
    // comm (field 2) may contain spaces or parentheses. Fields after its last
    // closing parenthesis start with the process state (field 3).
    const auto stat = file.read(8192);
    const auto end = stat.lastIndexOf(')');
    if (end < 0) {
        return false;
    }
    const auto fields = stat.mid(end + 1).simplified().split(' ');
    return fields.size() > 19 && fields.at(0).size() == 1
        && fields.at(0) != "Z" && fields.at(0) != "X" && fields.at(0) != "x"
        && fields.at(19) == startTicks.toLatin1();
}

QJsonObject readActiveProgress()
{
    const QDir directory(QStringLiteral("/run/nexos-updates"));
    if (!protectedPath(QFileInfo(directory.absolutePath()), true)) {
        return {};
    }

    QJsonObject selected;
    QDateTime selectedStart;
    const auto entries = directory.entryInfoList({QStringLiteral("*.json")}, QDir::Files | QDir::NoSymLinks, QDir::Name);
    for (const auto &entry : entries) {
        if (!protectedPath(entry, false)) {
            continue;
        }
        QFile file(entry.absoluteFilePath());
        if (!file.open(QIODevice::ReadOnly)) {
            continue;
        }
        // Check the opened file too: progress is replaced atomically by root.
        struct stat metadata {};
        if (fstat(file.handle(), &metadata) != 0 || !S_ISREG(metadata.st_mode)
            || metadata.st_uid != 0 || (metadata.st_mode & (S_IWGRP | S_IWOTH))) {
            continue;
        }
        const auto data = file.read(16385);
        if (data.size() > 16384) {
            continue;
        }
        const auto progress = QJsonDocument::fromJson(data).object();
        const auto pidValue = progress.value(QStringLiteral("pid"));
        const int pid = pidValue.toInt(-1);
        const auto started = QDateTime::fromString(progress.value(QStringLiteral("startedAt")).toString(), Qt::ISODate);
        const auto stageStarted = QDateTime::fromString(progress.value(QStringLiteral("stageStartedAt")).toString(), Qt::ISODate);
        const auto updated = QDateTime::fromString(progress.value(QStringLiteral("updatedAt")).toString(), Qt::ISODate);
        if (progress.value(QStringLiteral("version")).toInt() != 1
            || !pidValue.isDouble() || pid <= 0 || pidValue.toDouble() != pid
            || entry.fileName() != QStringLiteral("%1.json").arg(pid)
            || !progress.value(QStringLiteral("lockAcquired")).isBool()
            || !started.isValid() || !stageStarted.isValid() || !updated.isValid()
            || progress.value(QStringLiteral("stage")).toString().isEmpty()
            || !liveProgressProcess(pid, progress.value(QStringLiteral("processStartTicks")).toString())) {
            continue;
        }
        const bool ownsLock = progress.value(QStringLiteral("lockAcquired")).toBool();
        const bool selectedOwnsLock = selected.value(QStringLiteral("lockAcquired")).toBool();
        if (selected.isEmpty() || (ownsLock && !selectedOwnsLock)
            || (ownsLock == selectedOwnsLock && started < selectedStart)) {
            selected = progress;
            selectedStart = started;
        }
    }
    return selected;
}

QString stageLabel(const QString &stage)
{
    if (stage == QStringLiteral("waiting-lock")) {
        return UpdateSettings::tr("Waiting for another NexOS operation");
    }
    if (stage == QStringLiteral("checking-configuration")) {
        return UpdateSettings::tr("Checking the system configuration");
    }
    if (stage == QStringLiteral("checking-recovery")) {
        return UpdateSettings::tr("Checking system recovery");
    }
    if (stage == QStringLiteral("fetching-release")) {
        return UpdateSettings::tr("Fetching the latest stable release");
    }
    if (stage == QStringLiteral("checking-graphics")) {
        return UpdateSettings::tr("Checking the graphics configuration");
    }
    if (stage == QStringLiteral("preparing-backup")) {
        return UpdateSettings::tr("Preparing a system backup");
    }
    if (stage == QStringLiteral("building-system")) {
        return UpdateSettings::tr("Building and applying the system update");
    }
    if (stage == QStringLiteral("recording-result")) {
        return UpdateSettings::tr("Recording the update result");
    }
    if (stage == QStringLiteral("recovering")) {
        return UpdateSettings::tr("Checking recovery after an interrupted update");
    }
    return UpdateSettings::tr("Updating NexOS");
}

QString elapsedText(qint64 seconds)
{
    seconds = qMax<qint64>(0, seconds);
    return UpdateSettings::tr("%1 min %2 s").arg(seconds / 60).arg(seconds % 60);
}

bool updatedKernel()
{
    const auto booted = QFileInfo(QStringLiteral("/run/booted-system/kernel")).canonicalFilePath();
    const auto current = QFileInfo(QStringLiteral("/run/current-system/kernel")).canonicalFilePath();
    return !booted.isEmpty() && !current.isEmpty() && booted != current;
}
}

UpdateSettings::UpdateSettings(QObject *parent)
    : QObject(parent)
{
    connect(&process, &QProcess::stateChanged, this, [this] {
        rememberBusyStart();
        Q_EMIT changed();
    });
    connect(&process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart) {
            errorMessage = tr("Could not start the update check.");
            Q_EMIT changed();
        }
    });
    connect(&process, &QProcess::finished, this, [this](int code, QProcess::ExitStatus status) {
        if (status == QProcess::NormalExit && code == 126) {
            errorMessage = tr("Update check cancelled.");
        } else if (status == QProcess::NormalExit && code == 127) {
            errorMessage = tr("The update check could not be authorized or started.");
        } else if (status != QProcess::NormalExit || code != 0) {
            errorMessage = tr("The update service could not complete the check.");
        }
        refresh();
        Q_EMIT changed();
    });

    auto *timer = new QTimer(this);
    timer->setInterval(2000);
    connect(timer, &QTimer::timeout, this, &UpdateSettings::refresh);
    timer->start();
    refresh();
}

QString UpdateSettings::release() const
{
    const auto source = lockedInput.value(QStringLiteral("locked")).toObject();
    const auto revision = source.value(QStringLiteral("rev")).toString();
    return revision.isEmpty() ? tr("Unknown") : revision.left(12);
}

QString UpdateSettings::lastCheck() const
{
    const auto timestamp = QDateTime::fromString(lastResult.value(QStringLiteral("checkedAt")).toString(), Qt::ISODate);
    return timestamp.isValid() ? QLocale().toString(timestamp.toLocalTime(), QLocale::ShortFormat) : tr("No recorded check");
}

QString UpdateSettings::result() const
{
    if (!enrolled()) {
        return tr("This computer is not enrolled in the NexOS stable channel.");
    }
    const auto state = lastResult.value(QStringLiteral("result")).toString();
    if (state == QStringLiteral("current")) {
        return tr("NexOS is current.");
    }
    if (state == QStringLiteral("updated")) {
        return tr("Update applied.");
    }
    if (state == QStringLiteral("restart-required")) {
        return tr("Restart to apply the pending system configuration.");
    }
    if (state == QStringLiteral("check-failed")) {
        return tr("Could not check for updates.");
    }
    if (state == QStringLiteral("graphics-check-failed")) {
        return tr("Could not check this computer for automatic NVIDIA setup.");
    }
    if (state == QStringLiteral("apply-failed")) {
        return tr("Could not apply the update.");
    }
    if (state == QStringLiteral("held")) {
        return tr("This release is on hold. Open Backups to resume stable updates.");
    }
    if (state == QStringLiteral("backup-failed")) {
        return tr("The update stopped because NexOS could not save a verified system backup.");
    }
    if (state == QStringLiteral("recovery-required")) {
        return tr("System recovery needs your attention. Open Backups to restore a verified system backup.");
    }
    return tr("No recorded result");
}

QString UpdateSettings::failureDetails() const
{
    const auto state = lastResult.value(QStringLiteral("result")).toString();
    const auto exitCode = lastResult.value(QStringLiteral("exitCode"));
    if (!state.endsWith(QStringLiteral("-failed")) && state != QStringLiteral("recovery-required")
        && (!exitCode.isDouble() || exitCode.toInt() == 0)) {
        return {};
    }
    QStringList details;
    const auto stage = lastResult.value(QStringLiteral("stage")).toString();
    if (!stage.isEmpty()) {
        details.append(tr("Phase: %1").arg(stageLabel(stage)));
    }
    if (exitCode.isDouble()) {
        details.append(tr("Exit code: %1").arg(exitCode.toInt()));
    }
    const auto message = lastResult.value(QStringLiteral("message")).toString();
    if (!message.isEmpty() && message.size() <= 1024) {
        details.append(message);
    }
    return details.join(QStringLiteral("\n"));
}

QString UpdateSettings::progressMessage() const
{
    if (!activeProgress.isEmpty()) {
        const auto message = activeProgress.value(QStringLiteral("message")).toString();
        return !message.isEmpty() && message.size() <= 1024
            ? message : stageLabel(activeProgress.value(QStringLiteral("stage")).toString());
    }
    if (serviceRunning) {
        return tr("The update service is running. Detailed progress is not available for this check.");
    }
    if (process.state() != QProcess::NotRunning) {
        return tr("Requesting authorization and starting the update check…");
    }
    return {};
}

QString UpdateSettings::progressElapsed() const
{
    const auto now = QDateTime::currentDateTimeUtc();
    if (!activeProgress.isEmpty()) {
        const auto started = QDateTime::fromString(activeProgress.value(QStringLiteral("startedAt")).toString(), Qt::ISODate);
        const auto stageStarted = QDateTime::fromString(activeProgress.value(QStringLiteral("stageStartedAt")).toString(), Qt::ISODate);
        return tr("This phase: %1 · Total: %2").arg(elapsedText(stageStarted.secsTo(now)), elapsedText(started.secsTo(now)));
    }
    if (busy() && observedBusyAt.isValid()) {
        return tr("Activity observed for %1").arg(elapsedText(observedBusyAt.secsTo(now)));
    }
    return {};
}

bool UpdateSettings::enrolled() const
{
    const auto source = lockedInput.value(QStringLiteral("original")).toObject();
    return source.value(QStringLiteral("type")) == QStringLiteral("github")
        && source.value(QStringLiteral("owner")) == QStringLiteral("robotmindio")
        && source.value(QStringLiteral("repo")) == QStringLiteral("nexos")
        && source.value(QStringLiteral("ref")) == QStringLiteral("stable");
}

void UpdateSettings::checkNow()
{
    if (!busy() && enrolled()) {
        errorMessage.clear();
        process.start(QStringLiteral("/run/wrappers/bin/pkexec"),
                      {QStringLiteral("--disable-internal-agent"), QStringLiteral(NEXOS_START_UPDATE)});
    }
}

void UpdateSettings::refresh()
{
    const auto input = readNexosInput();
    const auto status = readObject(QStringLiteral("/var/lib/nexos-updates/status.json"));
    const auto progress = readActiveProgress();
    const bool restart = updatedKernel();
    const bool different = input != lockedInput || status != lastResult || progress != activeProgress || restart != kernelChanged;
    if (different) {
        if (status != lastResult) {
            errorMessage.clear();
        }
        lockedInput = input;
        lastResult = status;
        activeProgress = progress;
        kernelChanged = restart;
    }
    rememberBusyStart();
    // The timestamps do not change while a phase is running; notify on each
    // poll so its elapsed time continues advancing in an open panel.
    if (different || busy()) {
        Q_EMIT changed();
    }

    // Read state from PID 1 so timer-triggered checks appear in the open panel.
    auto message = QDBusMessage::createMethodCall(QStringLiteral("org.freedesktop.systemd1"),
                                                  QStringLiteral("/org/freedesktop/systemd1/unit/update_2dnexos_2eservice"),
                                                  QStringLiteral("org.freedesktop.DBus.Properties"),
                                                  QStringLiteral("Get"));
    message << QStringLiteral("org.freedesktop.systemd1.Unit") << QStringLiteral("ActiveState");
    auto *watcher = new QDBusPendingCallWatcher(QDBusConnection::systemBus().asyncCall(message, 1500), this);
    connect(watcher, &QDBusPendingCallWatcher::finished, this, [this](QDBusPendingCallWatcher *call) {
        const QDBusPendingReply<QDBusVariant> reply(*call);
        const auto state = reply.isError() ? QString() : reply.value().variant().toString();
        const bool running = state == QStringLiteral("activating") || state == QStringLiteral("active")
            || state == QStringLiteral("deactivating");
        if (serviceRunning != running) {
            serviceRunning = running;
            rememberBusyStart();
            Q_EMIT changed();
        }
        call->deleteLater();
    });
}

void UpdateSettings::rememberBusyStart()
{
    if (busy() && !observedBusyAt.isValid()) {
        observedBusyAt = QDateTime::currentDateTimeUtc();
    } else if (!busy()) {
        observedBusyAt = {};
    }
}
