#pragma once

#include <QJsonObject>
#include <QObject>
#include <QProcess>
#include <QUrl>
#include <QVariantMap>

class RecoverySettings : public QObject
{
    Q_OBJECT
    Q_PROPERTY(bool statusReady READ statusReady NOTIFY changed)
    Q_PROPERTY(bool configured READ configured NOTIFY changed)
    Q_PROPERTY(QString destination READ destination NOTIFY changed)
    Q_PROPERTY(QString lastSuccess READ lastSuccess NOTIFY changed)
    Q_PROPERTY(bool lastBackupFailed READ lastBackupFailed NOTIFY changed)
    Q_PROPERTY(QStringList protectedPaths READ protectedPaths NOTIFY changed)
    Q_PROPERTY(bool mirrorConfigured READ mirrorConfigured NOTIFY changed)
    Q_PROPERTY(QString mirrorLastSuccess READ mirrorLastSuccess NOTIFY changed)
    Q_PROPERTY(bool mirrorFailed READ mirrorFailed NOTIFY changed)
    Q_PROPERTY(bool historyLoaded READ historyLoaded NOTIFY changed)
    Q_PROPERTY(bool usesConfiguredRepository READ usesConfiguredRepository NOTIFY changed)
    Q_PROPERTY(QVariantList entries READ entries NOTIFY changed)
    Q_PROPERTY(QVariantMap selected READ selected NOTIFY changed)
    Q_PROPERTY(bool canRestore READ canRestore NOTIFY changed)
    Q_PROPERTY(QString recoveredPath READ recoveredPath NOTIFY changed)
    Q_PROPERTY(bool busy READ busy NOTIFY changed)
    Q_PROPERTY(QString activity READ activity NOTIFY changed)
    Q_PROPERTY(QString message READ message NOTIFY changed)
    Q_PROPERTY(bool failed READ failed NOTIFY changed)

public:
    explicit RecoverySettings(QObject *parent = nullptr);

    bool statusReady() const { return statusAvailable; }
    bool configured() const;
    QString destination() const;
    QString lastSuccess() const;
    bool lastBackupFailed() const;
    QStringList protectedPaths() const;
    bool mirrorConfigured() const;
    QString mirrorLastSuccess() const;
    bool mirrorFailed() const;
    bool historyLoaded() const { return loaded; }
    bool usesConfiguredRepository() const { return savedConnection; }
    QVariantList entries() const { return points; }
    QVariantMap selected() const { return point; }
    bool canRestore() const { return restorable; }
    QString recoveredPath() const { return recoveredData; }
    bool busy() const { return command != Command::Idle; }
    QString activity() const;
    QString message() const { return feedback; }
    bool failed() const { return feedbackIsError; }

    Q_INVOKABLE void refresh();
    Q_INVOKABLE void configure(const QVariantMap &input);
    Q_INVOKABLE void backup();
    Q_INVOKABLE void disable();
    Q_INVOKABLE void openConfigured();
    Q_INVOKABLE void openRepository(const QVariantMap &input);
    Q_INVOKABLE void closeHistory();
    Q_INVOKABLE void preview(const QString &id);
    Q_INVOKABLE void restore(bool onlyFiles);
    Q_INVOKABLE QString homeRelativePath(const QUrl &folder) const;

Q_SIGNALS:
    void changed();
    void configurationSaved();

private:
    enum class Command { Idle, Status, Configure, Backup, Disable, List, Show, Restore };

    void run(Command next, const QStringList &arguments, const QJsonObject &input = {});
    void runHistory(Command next, const QString &verb, const QStringList &arguments = {});
    void finished(int code, QProcess::ExitStatus status);
    void setFeedback(const QString &message, bool error = false);
    void loadStatus();
    QJsonObject connection(const QVariantMap &input, bool configuring);

    QProcess process;
    Command command = Command::Idle;
    QJsonObject state;
    QJsonObject repositoryConnection;
    QVariantList points;
    QVariantMap point;
    QString feedback;
    QString recoveredData;
    QString restoreTarget;
    bool statusAvailable = false;
    bool savedConnection = false;
    bool browsing = false;
    bool loaded = false;
    bool restorable = false;
    bool filesOnlyRestore = false;
    bool feedbackIsError = false;
};
