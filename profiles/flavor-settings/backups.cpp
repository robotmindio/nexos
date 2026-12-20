#include "backups.h"

#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocale>
#include <algorithm>
#include <utility>

namespace {
constexpr auto systemProgram = NEXOS_SYSTEM_BACKUP;
constexpr auto personalProgram = NEXOS_PERSONAL_BACKUP;

QStringList stringList(const QJsonArray &values)
{
    QStringList result;
    for (const auto &value : values) {
        if (value.isString()) {
            result.append(value.toString());
        }
    }
    return result;
}

QVariantList readHistory(const QJsonArray &entries, bool system)
{
    QVariantList history;
    const QLocale locale;
    const auto today = QDate::currentDate();
    for (const auto &value : entries) {
        const auto object = value.toObject();
        const auto id = object.value(QStringLiteral("id")).toString();
        if (id.isEmpty()) {
            continue;
        }
        const auto created = QDateTime::fromString(object.value(QStringLiteral("createdAt")).toString(), Qt::ISODate);
        const auto local = created.toLocalTime();
        const auto day = local.date();
        const auto longDate = locale.toString(day, QLocale::LongFormat);
        const auto clock = locale.toString(local.time(), QLocale::ShortFormat);
        auto dayLabel = longDate;
        if (!day.isValid()) {
            dayLabel = BackupSettings::tr("Date unknown");
        } else if (day == today) {
            dayLabel = BackupSettings::tr("Today");
        } else if (day == today.addDays(-1)) {
            dayLabel = BackupSettings::tr("Yesterday");
        }
        history.append(QVariantMap {
            {QStringLiteral("id"), id},
            {QStringLiteral("system"), system},
            {QStringLiteral("time"), created},
            {QStringLiteral("day"), day.toString(Qt::ISODate)},
            {QStringLiteral("dayLabel"), dayLabel},
            {QStringLiteral("clock"), clock},
            {QStringLiteral("date"), created.isValid() ? BackupSettings::tr("%1 at %2").arg(longDate, clock) : dayLabel},
            {QStringLiteral("restorable"), object.value(QStringLiteral("restorable")).toBool(true)},
        });
    }
    return history;
}
}

QString BackupSettings::activity() const
{
    switch (command) {
    case Command::ListSystem:
    case Command::ListPersonal:
        return tr("Reading backup history…");
    case Command::Preview:
        return tr("Opening backup…");
    case Command::Save:
        return systemCommand ? tr("Saving system configuration…") : tr("Saving personal settings…");
    case Command::Restore:
        return tr("Restoring backup…");
    case Command::Resume:
        return tr("Resuming updates…");
    case Command::Export:
        return tr("Exporting backup…");
    case Command::Import:
        return tr("Importing backup…");
    case Command::Idle:
        return {};
    }
    return {};
}

BackupSettings::BackupSettings(QObject *parent)
    : QObject(parent)
    , systemSpace(tr("Unknown"))
    , personalSpace(tr("Unknown"))
{
    connect(&process, &QProcess::finished, this, &BackupSettings::finished);
    connect(&process,
            &QProcess::errorOccurred,
            this,
            [this](QProcess::ProcessError error) {
                if (error == QProcess::FailedToStart && busy()) {
                    finished(-1, QProcess::CrashExit);
                }
            },
            Qt::QueuedConnection);
}

void BackupSettings::run(Command next, bool system, const QStringList &arguments, bool admin, const QString &password)
{
    command = next;
    systemCommand = system;
    Q_EMIT changed();
    const auto program = QString::fromUtf8(system ? systemProgram : personalProgram);
    if (admin) {
        process.start(QStringLiteral("/run/wrappers/bin/pkexec"),
                      QStringList {QStringLiteral("--disable-internal-agent"), program} + arguments);
    } else {
        process.start(program, arguments);
    }

    if (!password.isEmpty()) {
        process.write(password.toUtf8() + '\n');
    }
    process.closeWriteChannel();
}

void BackupSettings::setFeedback(const QString &text, bool error)
{
    feedback = text;
    feedbackIsError = error;
}

void BackupSettings::refresh()
{
    if (!busy()) {
        setFeedback({});
        loadHistory();
    }
}

void BackupSettings::loadHistory()
{
    listErrors.clear();
    run(Command::ListSystem, true, {QStringLiteral("list")});
}

void BackupSettings::preview(const QString &id, bool system)
{
    if (busy()) {
        return;
    }
    const auto found = std::find_if(history.cbegin(), history.cend(), [&id, system](const QVariant &value) {
        const auto entry = value.toMap();
        return entry.value(QStringLiteral("id")).toString() == id && entry.value(QStringLiteral("system")).toBool() == system;
    });
    if (found == history.cend()) {
        return;
    }
    selection = found->toMap();
    selectedPaths.clear();
    selectedChanges.clear();
    comparison = false;
    selectedPackages.clear();
    selectedFlavor.clear();
    recoverableApps = false;
    restorable = false;
    setFeedback({});
    run(Command::Preview, system, {QStringLiteral("show"), id});
}

void BackupSettings::save(bool system)
{
    if (!busy() && (!system || pending.isEmpty())) {
        setFeedback({});
        run(Command::Save, system, {QStringLiteral("save")}, system);
    }
}

void BackupSettings::restore(bool installApps)
{
    if (!busy() && restorable) {
        const bool system = selection.value(QStringLiteral("system")).toBool();
        if (system && !pending.isEmpty() && pending != QStringLiteral("blocked")) {
            return;
        }
        QStringList arguments {QStringLiteral("restore"), QStringLiteral("--yes")};
        if (!system && installApps && recoverableApps) {
            arguments << QStringLiteral("--apps");
        }
        arguments << selection.value(QStringLiteral("id")).toString();
        setFeedback({});
        run(Command::Restore, system, arguments, system);
    }
}

void BackupSettings::resume()
{
    if (!busy() && !held.isEmpty() && pending.isEmpty()) {
        setFeedback({});
        run(Command::Resume, true, {QStringLiteral("resume")}, true);
    }
}

void BackupSettings::exportBackup(const QUrl &folder, const QString &password)
{
    portable(Command::Export, folder, password);
}

void BackupSettings::importBackup(const QUrl &folder, const QString &password)
{
    portable(Command::Import, folder, password);
}

void BackupSettings::portable(Command next, const QUrl &folder, const QString &password)
{
    if (busy() || (next == Command::Export && (selection.isEmpty() || selection.value(QStringLiteral("system")).toBool()))) {
        return;
    }
    if (!folder.isLocalFile() || folder.toLocalFile().isEmpty() || password.isEmpty()
        || password.contains(QLatin1Char('\n')) || password.contains(QLatin1Char('\r'))) {
        setFeedback(tr("Choose a backup folder and enter its password."), true);
        Q_EMIT changed();
        return;
    }
    QStringList arguments {next == Command::Export ? QStringLiteral("export") : QStringLiteral("import"),
                           QStringLiteral("--repository"), folder.toLocalFile()};
    if (next == Command::Export) {
        arguments << QStringLiteral("--id") << selection.value(QStringLiteral("id")).toString();
    }
    setFeedback({});
    run(next, false, arguments, false, password);
}

void BackupSettings::receiveList(bool system, const QByteArray &output, const QString &error)
{
    const auto list = QJsonDocument::fromJson(output).object();
    const auto rows = list.value(QStringLiteral("entries"));
    const auto bytes = list.value(QStringLiteral("bytes"));
    const bool valid = error.isEmpty() && rows.isArray() && bytes.isDouble() && bytes.toInteger(-1) >= 0;
    const auto space = valid ? QLocale().formattedDataSize(bytes.toInteger()) : tr("Unavailable");
    const auto entries = valid ? readHistory(rows.toArray(), system) : QVariantList {};
    if (system) {
        held = valid ? list.value(QStringLiteral("heldRelease")).toString() : QString();
        pending = valid ? list.value(QStringLiteral("pending")).toString() : QString();
        systemSpace = space;
        systemHistory = entries;
    } else {
        personalSpace = space;
        personalHistory = entries;
    }
    if (!valid) {
        const auto description = system ? tr("Could not read system backups.") : tr("Could not read personal backups.");
        listErrors.append(error.isEmpty() ? description : description + QLatin1Char(' ') + error);
    }
}

void BackupSettings::finished(int code, QProcess::ExitStatus status)
{
    const auto completed = command;
    const bool system = systemCommand;
    const auto output = process.readAllStandardOutput();
    const auto errorOutput = QString::fromUtf8(process.readAllStandardError().right(1200)).trimmed();
    QString error;
    if (status == QProcess::NormalExit && code == 126 && system) {
        error = tr("Authentication cancelled.");
    } else if (status == QProcess::NormalExit && code == 127 && system) {
        error = tr("The action could not be authorized or started.");
    } else if (status != QProcess::NormalExit || code != 0) {
        if (completed == Command::Export || completed == Command::Import) {
            error = completed == Command::Export ? tr("Could not export the backup. Check the folder and password.")
                                                  : tr("Could not import the backup. Check the folder and password.");
        } else {
            error = errorOutput.isEmpty() ? tr("The backup command could not complete.") : errorOutput;
        }
    }
    command = Command::Idle;

    switch (completed) {
    case Command::ListSystem:
        receiveList(true, output, error);
        run(Command::ListPersonal, false, {QStringLiteral("list")});
        return;
    case Command::ListPersonal:
        receiveList(false, output, error);
        history = systemHistory + personalHistory;
        std::stable_sort(history.begin(), history.end(), [](const QVariant &left, const QVariant &right) {
            return left.toMap().value(QStringLiteral("time")).toDateTime() > right.toMap().value(QStringLiteral("time")).toDateTime();
        });
        if (!listErrors.isEmpty()) {
            setFeedback(listErrors.join(QLatin1Char('\n')), true);
        }
        if (const auto id = std::exchange(importedId, QString()); !id.isEmpty()) {
            const auto exists = std::any_of(personalHistory.cbegin(), personalHistory.cend(), [&id](const QVariant &entry) {
                return entry.toMap().value(QStringLiteral("id")).toString() == id;
            });
            if (exists) {
                Q_EMIT changed();
                Q_EMIT imported(id);
                return;
            }
        }
        break;
    case Command::Preview: {
        const auto detail = QJsonDocument::fromJson(output).object();
        const auto paths = detail.value(QStringLiteral("paths"));
        if (error.isEmpty() && paths.isArray()) {
            selectedPaths = stringList(paths.toArray());
            const auto changes = detail.value(QStringLiteral("changedPaths"));
            comparison = changes.isArray() && !detail.value(QStringLiteral("baseline")).toBool(true);
            if (comparison) {
                selectedChanges = stringList(changes.toArray());
            }
            if (!system) {
                selectedFlavor = detail.value(QStringLiteral("flavor")).toString();
                const auto packages = detail.value(QStringLiteral("packages")).toArray();
                for (const auto &value : packages) {
                    const auto package = value.toObject();
                    const auto name = package.value(QStringLiteral("name")).toString();
                    const auto source = package.value(QStringLiteral("source")).toString();
                    if (!name.isEmpty()) {
                        selectedPackages.append(QVariantMap {
                            {QStringLiteral("name"), name},
                            {QStringLiteral("source"), source},
                        });
                        recoverableApps = recoverableApps || !source.isEmpty();
                    }
                }
            }
            restorable = detail.value(QStringLiteral("restorable")).toBool(true);
        } else if (error.isEmpty()) {
            error = tr("Could not read the backup preview.");
        }
        break;
    }
    case Command::Save:
        if (error.isEmpty()) {
            const auto saved = QJsonDocument::fromJson(output).object();
            if (!system && !saved.value(QStringLiteral("changed")).toBool(true)) {
                setFeedback(tr("Your settings are already backed up."));
            } else {
                setFeedback(system ? tr("System backup saved.") : tr("Personal backup saved."));
            }
        }
        break;
    case Command::Restore:
        if (error.isEmpty()) {
            setFeedback(system ? tr("System restore is ready. Restart to use the restored configuration.")
                               : tr("Personal backup restored. Sign out and back in if an app still shows the previous settings."));
        }
        break;
    case Command::Resume:
        if (error.isEmpty()) {
            setFeedback(tr("The stable update can run again."));
        }
        break;
    case Command::Export:
        if (error.isEmpty()) {
            setFeedback(tr("Personal backup exported."));
        }
        break;
    case Command::Import:
        if (error.isEmpty()) {
            importedId = QJsonDocument::fromJson(output).object().value(QStringLiteral("id")).toString();
            setFeedback(tr("Backup added to your history."));
        }
        break;
    case Command::Idle:
        return;
    }

    if (!error.isEmpty()) {
        setFeedback(error, true);
    }
    if (completed == Command::Save || completed == Command::Restore || completed == Command::Resume || completed == Command::Import) {
        loadHistory();
        return;
    }
    Q_EMIT changed();
}
