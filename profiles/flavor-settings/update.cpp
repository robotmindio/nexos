#include "update.h"

#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusPendingCallWatcher>
#include <QDBusPendingReply>
#include <QDBusVariant>
#include <QDateTime>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QLocale>
#include <QTimer>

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
    connect(&process, &QProcess::stateChanged, this, &UpdateSettings::changed);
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
    const bool restart = updatedKernel();
    if (input != lockedInput || status != lastResult || restart != kernelChanged) {
        if (status != lastResult) {
            errorMessage.clear();
        }
        lockedInput = input;
        lastResult = status;
        kernelChanged = restart;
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
            Q_EMIT changed();
        }
        call->deleteLater();
    });
}
