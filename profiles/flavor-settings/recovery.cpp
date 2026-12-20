#include "recovery.h"

#include <QDateTime>
#include <QDir>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLocale>
#include <algorithm>
#include <utility>

namespace {
QString dateLabel(const QString &value)
{
    const auto time = QDateTime::fromString(value, Qt::ISODate);
    return time.isValid() ? QLocale().toString(time.toLocalTime(), QLocale::ShortFormat) : QString();
}

QStringList strings(const QJsonValue &value)
{
    QStringList result;
    for (const auto &entry : value.toArray()) {
        if (entry.isString()) {
            result.append(entry.toString());
        }
    }
    return result;
}

QVariantMap pointFields(const QJsonObject &object)
{
    const auto data = object.value(QStringLiteral("data")).toObject();
    return {
        {QStringLiteral("id"), object.value(QStringLiteral("id")).toString()},
        {QStringLiteral("time"), QDateTime::fromString(object.value(QStringLiteral("createdAt")).toString(), Qt::ISODate)},
        {QStringLiteral("date"), dateLabel(object.value(QStringLiteral("createdAt")).toString())},
        {QStringLiteral("device"), object.value(QStringLiteral("device")).toString()},
        {QStringLiteral("flavor"), object.value(QStringLiteral("flavor")).toString()},
        {QStringLiteral("revision"), object.value(QStringLiteral("revision")).toString()},
        {QStringLiteral("paths"), strings(object.value(QStringLiteral("paths")))},
        {QStringLiteral("dataPaths"), strings(data.value(QStringLiteral("paths")))},
        {QStringLiteral("consistency"), data.value(QStringLiteral("consistency")).toString()},
        {QStringLiteral("packages"), object.value(QStringLiteral("packages")).toArray().toVariantList()},
    };
}

bool relativePath(const QString &path)
{
    return !path.isEmpty() && !QDir::isAbsolutePath(path) && path != QStringLiteral(".")
        && !path.split(QLatin1Char('/')).contains(QStringLiteral(".."));
}

bool validRepository(const QString &repository)
{
    if (QDir::isAbsolutePath(repository)) {
        return true;
    }
    if (!repository.startsWith(QStringLiteral("s3:https://"))) {
        return false;
    }
    const QUrl url(repository.sliced(3), QUrl::StrictMode);
    return url.isValid() && !url.host().isEmpty() && url.path().length() > 1
        && url.userInfo().isEmpty() && !url.hasQuery() && !url.hasFragment();
}
}

RecoverySettings::RecoverySettings(QObject *parent)
    : QObject(parent)
{
    connect(&process, &QProcess::finished, this, &RecoverySettings::finished);
    connect(&process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart && busy()) {
            finished(-1, QProcess::CrashExit);
        }
    }, Qt::QueuedConnection);
    connect(&process, &QProcess::readyReadStandardError, this, [this] {
        // Provider diagnostics can contain connection details. Keep them out of the UI and logs.
        process.readAllStandardError();
    });
}

bool RecoverySettings::configured() const
{
    return state.value(QStringLiteral("configured")).toBool();
}

QString RecoverySettings::destination() const
{
    const auto value = state.value(QStringLiteral("destination")).toString();
    return validRepository(value) ? value : QString();
}

QString RecoverySettings::lastSuccess() const
{
    return dateLabel(state.value(QStringLiteral("lastSuccess")).toString());
}

bool RecoverySettings::lastBackupFailed() const
{
    return !state.value(QStringLiteral("lastError")).toString().isEmpty();
}

QStringList RecoverySettings::protectedPaths() const
{
    return strings(state.value(QStringLiteral("coverage")).toObject().value(QStringLiteral("data")));
}

bool RecoverySettings::mirrorConfigured() const
{
    return state.value(QStringLiteral("github")).toObject().value(QStringLiteral("configured")).toBool();
}

QString RecoverySettings::mirrorLastSuccess() const
{
    return dateLabel(state.value(QStringLiteral("github")).toObject().value(QStringLiteral("lastSuccess")).toString());
}

bool RecoverySettings::mirrorFailed() const
{
    return !state.value(QStringLiteral("github")).toObject().value(QStringLiteral("lastError")).toString().isEmpty();
}

QString RecoverySettings::activity() const
{
    switch (command) {
    case Command::Status: return tr("Checking protection…");
    case Command::Configure: return tr("Setting up backup protection…");
    case Command::Backup: return tr("Saving the external backup…");
    case Command::Disable: return tr("Turning off backup protection…");
    case Command::List: return tr("Opening the backup repository…");
    case Command::Show: return tr("Loading backup details…");
    case Command::Restore: return filesOnlyRestore ? tr("Recovering the selected files…") : tr("Restoring the selected backup…");
    case Command::Idle: return {};
    }
    return {};
}

void RecoverySettings::run(Command next, const QStringList &arguments, const QJsonObject &input)
{
    command = next;
    Q_EMIT changed();
    process.start(QStringLiteral(NEXOS_RECOVERY), arguments);
    if (!input.isEmpty()) {
        process.write(QJsonDocument(input).toJson(QJsonDocument::Compact));
        process.write("\n");
    }
    process.closeWriteChannel();
}

void RecoverySettings::setFeedback(const QString &message, bool error)
{
    feedback = message;
    feedbackIsError = error;
}

void RecoverySettings::loadStatus()
{
    run(Command::Status, {QStringLiteral("status")});
}

void RecoverySettings::refresh()
{
    if (!busy()) {
        setFeedback({});
        loadStatus();
    }
}

void RecoverySettings::configure(const QVariantMap &input)
{
    if (busy()) {
        return;
    }
    const auto settings = connection(input, true);
    if (!settings.isEmpty()) {
        setFeedback({});
        run(Command::Configure, {QStringLiteral("configure")}, settings);
    }
}

void RecoverySettings::backup()
{
    if (!busy() && configured()) {
        setFeedback({});
        run(Command::Backup, {QStringLiteral("backup")});
    }
}

void RecoverySettings::disable()
{
    if (!busy() && configured()) {
        setFeedback({});
        run(Command::Disable, {QStringLiteral("disable")});
    }
}

void RecoverySettings::openConfigured()
{
    if (!busy() && configured()) {
        closeHistory();
        savedConnection = true;
        browsing = true;
        setFeedback({});
        runHistory(Command::List, QStringLiteral("list"));
    }
}

void RecoverySettings::openRepository(const QVariantMap &input)
{
    if (busy()) {
        return;
    }
    const auto settings = connection(input, false);
    if (!settings.isEmpty()) {
        closeHistory();
        repositoryConnection = settings;
        browsing = true;
        setFeedback({});
        runHistory(Command::List, QStringLiteral("list"));
    }
}

void RecoverySettings::closeHistory()
{
    repositoryConnection = {};
    savedConnection = false;
    browsing = false;
    loaded = false;
    points.clear();
    point.clear();
    recoveredData.clear();
    restorable = false;
    Q_EMIT changed();
}

void RecoverySettings::runHistory(Command next, const QString &verb, const QStringList &arguments)
{
    QStringList commandLine{verb};
    if (savedConnection) {
        commandLine.append(QStringLiteral("--configured"));
    }
    commandLine.append(arguments);
    run(next, commandLine, repositoryConnection);
}

void RecoverySettings::preview(const QString &id)
{
    if (!busy() && browsing) {
        const auto match = std::find_if(points.cbegin(), points.cend(), [&id](const QVariant &item) {
            return item.toMap().value(QStringLiteral("id")).toString() == id;
        });
        if (match != points.cend()) {
            point = match->toMap();
            recoveredData.clear();
            restorable = false;
            setFeedback({});
            runHistory(Command::Show, QStringLiteral("show"), {id});
        }
    }
}

void RecoverySettings::restore(bool onlyFiles)
{
    if (!busy() && browsing && restorable && (!onlyFiles || !point.value(QStringLiteral("dataPaths")).toStringList().isEmpty())) {
        filesOnlyRestore = onlyFiles;
        recoveredData.clear();
        setFeedback({});
        QStringList arguments{QStringLiteral("--yes")};
        if (onlyFiles) {
            arguments.append(QStringLiteral("--only-files"));
        }
        restoreTarget = point.value(QStringLiteral("id")).toString();
        arguments.append(restoreTarget);
        runHistory(Command::Restore, QStringLiteral("restore"), arguments);
    }
}

QString RecoverySettings::homeRelativePath(const QUrl &folder) const
{
    if (folder.isLocalFile()) {
        const auto relative = QDir(QDir::homePath()).relativeFilePath(folder.toLocalFile());
        if (relativePath(relative)) {
            return relative;
        }
    }
    return {};
}

QJsonObject RecoverySettings::connection(const QVariantMap &input, bool configuring)
{
    const auto text = [&input](QLatin1StringView key) { return input.value(QString(key)).toString(); };
    const auto invalid = [this](const QString &message) {
        setFeedback(message, true);
        Q_EMIT changed();
        return QJsonObject {};
    };
    const auto repository = text(QLatin1StringView("repository")).trimmed();
    const auto password = text(QLatin1StringView("password"));
    if (!validRepository(repository) || password.isEmpty()) {
        return invalid(tr("Choose a mounted folder or enter an HTTPS S3 repository and its backup password."));
    }

    const auto access = text(QLatin1StringView("accessKey")).trimmed();
    const auto secret = text(QLatin1StringView("secretKey")).trimmed();
    const auto session = text(QLatin1StringView("sessionToken")).trimmed();
    if (access.isEmpty() != secret.isEmpty() || (!session.isEmpty() && access.isEmpty())) {
        return invalid(tr("Enter both S3 keys when using a session token or explicit credentials."));
    }

    QJsonObject result {{QStringLiteral("repository"), repository}, {QStringLiteral("password"), password}};
    if (!access.isEmpty()) {
        result.insert(QStringLiteral("accessKey"), access);
        result.insert(QStringLiteral("secretKey"), secret);
    }
    if (!session.isEmpty()) {
        result.insert(QStringLiteral("sessionToken"), session);
    }
    if (configuring) {
        const auto github = text(QLatin1StringView("githubRepository")).trimmed();
        const auto token = text(QLatin1StringView("githubToken")).trimmed();
        if (github.isEmpty() != token.isEmpty()) {
            return invalid(tr("Enter both the GitHub repository and its access token to enable the mirror."));
        }
        if (!github.isEmpty()) {
            result.insert(QStringLiteral("githubRepository"), github);
            result.insert(QStringLiteral("githubToken"), token);
        }

        QJsonArray paths;
        auto seen = QStringList {};
        for (const auto &line : text(QLatin1StringView("paths")).split(QLatin1Char('\n'), Qt::SkipEmptyParts)) {
            const auto value = line.trimmed();
            if (value.isEmpty()) {
                continue;
            }
            if (!relativePath(value)) {
                return invalid(tr("Enter data paths relative to your home folder, such as Documents."));
            }
            const auto clean = QDir::cleanPath(value);
            if (!seen.contains(clean)) {
                paths.append(clean);
                seen.append(clean);
            }
        }
        result.insert(QStringLiteral("include"), paths);
    }
    return result;
}

void RecoverySettings::finished(int code, QProcess::ExitStatus status)
{
    const auto completed = std::exchange(command, Command::Idle);
    const auto result = QJsonDocument::fromJson(process.readAllStandardOutput()).object();
    process.readAllStandardError();
    const bool success = status == QProcess::NormalExit && code == 0;

    switch (completed) {
    case Command::Status:
        if (success && result.value(QStringLiteral("configured")).isBool()) {
            state = result;
            statusAvailable = true;
        } else {
            statusAvailable = false;
            setFeedback(tr("Could not read backup protection status."), true);
        }
        break;
    case Command::Configure:
        setFeedback(success ? tr("Backup protection is on.") : tr("Could not set up backup protection. Check the destination and credentials."),
                    !success);
        if (success) {
            Q_EMIT configurationSaved();
        }
        loadStatus();
        return;
    case Command::Backup:
        setFeedback(success ? tr("External backup saved.") : tr("Could not finish the external backup. Check the destination and try again."),
                    !success);
        loadStatus();
        return;
    case Command::Disable:
        setFeedback(success ? tr("Backup protection is off.") : tr("Could not turn off backup protection."), !success);
        loadStatus();
        return;
    case Command::List:
        if (browsing) {
            const auto entries = result.value(QStringLiteral("entries"));
            loaded = success && entries.isArray();
            for (const auto &entry : entries.toArray()) {
                const auto item = pointFields(entry.toObject());
                if (!item.value(QStringLiteral("id")).toString().isEmpty()) {
                    points.append(item);
                }
            }
            std::stable_sort(points.begin(), points.end(), [](const QVariant &left, const QVariant &right) {
                return left.toMap().value(QStringLiteral("time")).toDateTime() > right.toMap().value(QStringLiteral("time")).toDateTime();
            });
            if (!loaded) {
                setFeedback(tr("Could not open the backup repository. Check the location and credentials."), true);
            }
        }
        break;
    case Command::Show:
        if (browsing && success && result.value(QStringLiteral("id")).toString() == point.value(QStringLiteral("id")).toString()) {
            point = pointFields(result);
            restorable = result.value(QStringLiteral("scope")).toString() == QStringLiteral("user");
        } else if (browsing) {
            setFeedback(tr("Could not read the selected backup. Open it again to retry."), true);
        }
        break;
    case Command::Restore: {
        const auto expected = std::exchange(restoreTarget, QString());
        if (success && result.value(QStringLiteral("id")).toString() == expected) {
            recoveredData = result.value(QStringLiteral("dataPath")).toString();
            setFeedback(filesOnlyRestore ? tr("Selected files recovered.")
                                         : tr("Backup restored. Sign out and back in if apps still show the previous settings."));
        } else {
            setFeedback(tr("The restore could not finish. Review the backup before trying again."), true);
        }
        break;
    }
    case Command::Idle:
        return;
    }
    Q_EMIT changed();
}
