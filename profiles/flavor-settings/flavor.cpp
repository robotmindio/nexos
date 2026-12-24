#include "backups.h"
#include "recovery.h"
#include "update.h"

#include <QFile>
#include <QHash>
#include <QProcess>
#include <QString>

#include <KPluginFactory>
#include <KQuickConfigModule>

namespace {
QString readFlavor(const QString &releaseFile)
{
    QFile file(releaseFile);
    if (file.open(QIODevice::ReadOnly | QIODevice::Text)) {
        while (!file.atEnd()) {
            const auto line = file.readLine();
            if (line.startsWith("FLAVOR=")) {
                const auto flavor = QString::fromUtf8(line.sliced(7).trimmed());
                static const QHash<QString, QString> renamed = {
                    {QStringLiteral("console"), QStringLiteral("server")},
                    {QStringLiteral("plasma"), QStringLiteral("desktop")},
                    {QStringLiteral("personal-server"), QStringLiteral("server-nes")},
                    {QStringLiteral("personal-workstation"), QStringLiteral("desktop-nes")},
                };
                return renamed.value(flavor, flavor);
            }
        }
    }
    return {};
}
}

class FlavorSettings : public KQuickConfigModule
{
    Q_OBJECT
    Q_PROPERTY(QString selection READ selection WRITE setSelection NOTIFY selectionChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)
    Q_PROPERTY(QString status READ status NOTIFY statusChanged)
    Q_PROPERTY(QObject *updates READ updates CONSTANT)
    Q_PROPERTY(QObject *backups READ backups CONSTANT)
    Q_PROPERTY(QObject *recovery READ recovery CONSTANT)

public:
    FlavorSettings(QObject *parent, const KPluginMetaData &data)
        : KQuickConfigModule(parent, data)
        , updateSettings(this)
        , backupSettings(this)
        , recoverySettings(this)
    {
        setButtons(Apply);
        const auto updateButtons = [this] {
            setButtons(depth() <= 1 || needsSave() ? Apply : NoAdditionalButton);
        };
        connect(this, &KQuickConfigModule::depthChanged, this, updateButtons);
        connect(this, &KQuickConfigModule::needsSaveChanged, this, updateButtons);
        process.setProcessChannelMode(QProcess::MergedChannels);
        connect(&process, &QProcess::stateChanged, this, &FlavorSettings::busyChanged);
        connect(&process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) {
                setStatus(tr("Could not start the flavor switch: %1").arg(process.errorString()));
                setNeedsSave(selected != saved);
            }
        });
        connect(&process, &QProcess::finished, this, [this](int code, QProcess::ExitStatus result) {
            const auto output = process.readAll();
            if (result == QProcess::NormalExit && code == 0) {
                load();
                return;
            }
            if (code == 126) {
                setStatus(tr("Flavor change cancelled."));
            } else if (code == 127) {
                setStatus(tr("The flavor change could not be authorized or started."));
            } else {
                const auto details = QString::fromUtf8(output.right(1500)).trimmed();
                setStatus(tr("Could not change flavor. %1").arg(details));
            }
            setNeedsSave(selected != saved);
        });
    }

    QString selection() const { return selected; }
    bool busy() const { return process.state() != QProcess::NotRunning; }
    QString status() const { return message; }
    QObject *updates() { return &updateSettings; }
    QObject *backups() { return &backupSettings; }
    QObject *recovery() { return &recoverySettings; }

    void setSelection(const QString &value)
    {
        if (selected != value) {
            selected = value;
            setNeedsSave(selected != saved && !busy());
            Q_EMIT selectionChanged();
        }
    }

    void load() override
    {
        const auto running = readFlavor(QStringLiteral("/etc/nexos-release"));
        saved = readFlavor(QStringLiteral("/nix/var/nix/profiles/system/etc/nexos-release"));
        if (saved.isEmpty()) {
            saved = running;
        }
        setSelection(saved);
        setNeedsSave(false);
        setStatus(saved != running ? tr("Restart to start the selected flavor.") : QString());
    }

    void save() override
    {
        if (selected.isEmpty() || busy() || updateSettings.busy() || backupSettings.busy() || recoverySettings.busy()) {
            return;
        }
        setNeedsSave(false);
        setStatus(tr("Preparing the selected flavor…"));
        process.start(QStringLiteral("/run/wrappers/bin/pkexec"),
                      {QStringLiteral("--disable-internal-agent"), QStringLiteral(NEXOS_FLAVOR), selected});
    }

Q_SIGNALS:
    void selectionChanged();
    void busyChanged();
    void statusChanged();

private:
    void setStatus(const QString &value)
    {
        message = value;
        Q_EMIT statusChanged();
    }

    UpdateSettings updateSettings;
    BackupSettings backupSettings;
    RecoverySettings recoverySettings;
    QProcess process;
    QString selected;
    QString saved;
    QString message;
};

K_PLUGIN_CLASS_WITH_JSON(FlavorSettings, "kcm_nexos.json")

#include "flavor.moc"
