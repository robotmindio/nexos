#pragma once

#include <QObject>
#include <QProcess>
#include <QUrl>
#include <QVariantMap>

class BackupSettings : public QObject
{
    Q_OBJECT
    Q_PROPERTY(QVariantList entries READ entries NOTIFY changed)
    Q_PROPERTY(QVariantMap selected READ selected NOTIFY changed)
    Q_PROPERTY(QStringList paths READ paths NOTIFY changed)
    Q_PROPERTY(QStringList changedPaths READ changedPaths NOTIFY changed)
    Q_PROPERTY(bool hasComparison READ hasComparison NOTIFY changed)
    Q_PROPERTY(QVariantList packages READ packages NOTIFY changed)
    Q_PROPERTY(QString savedFlavor READ savedFlavor NOTIFY changed)
    Q_PROPERTY(bool canInstallApps READ canInstallApps NOTIFY changed)
    Q_PROPERTY(QString systemUsage READ systemUsage NOTIFY changed)
    Q_PROPERTY(QString personalUsage READ personalUsage NOTIFY changed)
    Q_PROPERTY(QString heldRelease READ heldRelease NOTIFY changed)
    Q_PROPERTY(QString pendingPhase READ pendingPhase NOTIFY changed)
    Q_PROPERTY(QString activity READ activity NOTIFY changed)
    Q_PROPERTY(QString message READ message NOTIFY changed)
    Q_PROPERTY(bool failed READ failed NOTIFY changed)
    Q_PROPERTY(bool busy READ busy NOTIFY changed)
    Q_PROPERTY(bool canRestore READ canRestore NOTIFY changed)

public:
    explicit BackupSettings(QObject *parent = nullptr);

    QVariantList entries() const { return history; }
    QVariantMap selected() const { return selection; }
    QStringList paths() const { return selectedPaths; }
    QStringList changedPaths() const { return selectedChanges; }
    bool hasComparison() const { return comparison; }
    QVariantList packages() const { return selectedPackages; }
    QString savedFlavor() const { return selectedFlavor; }
    bool canInstallApps() const { return recoverableApps; }
    QString systemUsage() const { return systemSpace; }
    QString personalUsage() const { return personalSpace; }
    QString heldRelease() const { return held; }
    QString pendingPhase() const { return pending; }
    QString activity() const;
    QString message() const { return feedback; }
    bool failed() const { return feedbackIsError; }
    bool busy() const { return command != Command::Idle; }
    bool canRestore() const { return restorable; }

    Q_INVOKABLE void refresh();
    Q_INVOKABLE void preview(const QString &id, bool system);
    Q_INVOKABLE void save(bool system);
    Q_INVOKABLE void restore(bool installApps);
    Q_INVOKABLE void resume();
    Q_INVOKABLE void exportBackup(const QUrl &folder, const QString &password);
    Q_INVOKABLE void importBackup(const QUrl &folder, const QString &password);

Q_SIGNALS:
    void changed();
    void imported(const QString &id);

private:
    enum class Command { Idle, ListSystem, ListPersonal, Preview, Save, Restore, Resume, Export, Import };

    void loadHistory();
    void run(Command next, bool system, const QStringList &arguments, bool admin = false, const QString &password = {});
    void finished(int code, QProcess::ExitStatus status);
    void receiveList(bool system, const QByteArray &output, const QString &error);
    void portable(Command next, const QUrl &folder, const QString &password);
    void setFeedback(const QString &text, bool error = false);

    QProcess process;
    Command command = Command::Idle;
    bool systemCommand = false;
    QVariantList history;
    QVariantList systemHistory;
    QVariantList personalHistory;
    QVariantMap selection;
    QStringList selectedPaths;
    QStringList selectedChanges;
    bool comparison = false;
    QVariantList selectedPackages;
    QString selectedFlavor;
    bool recoverableApps = false;
    QStringList listErrors;
    QString systemSpace;
    QString personalSpace;
    QString held;
    QString pending;
    QString importedId;
    QString feedback;
    bool feedbackIsError = false;
    bool restorable = false;
};
