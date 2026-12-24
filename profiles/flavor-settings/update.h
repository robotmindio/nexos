#pragma once

#include <QDateTime>
#include <QJsonObject>
#include <QObject>
#include <QProcess>

class UpdateSettings : public QObject
{
    Q_OBJECT
    Q_PROPERTY(QString release READ release NOTIFY changed)
    Q_PROPERTY(QString lastCheck READ lastCheck NOTIFY changed)
    Q_PROPERTY(QString result READ result NOTIFY changed)
    Q_PROPERTY(QString failureDetails READ failureDetails NOTIFY changed)
    Q_PROPERTY(QString progressMessage READ progressMessage NOTIFY changed)
    Q_PROPERTY(QString progressElapsed READ progressElapsed NOTIFY changed)
    Q_PROPERTY(QString requestError READ requestError NOTIFY changed)
    Q_PROPERTY(bool enrolled READ enrolled NOTIFY changed)
    Q_PROPERTY(bool busy READ busy NOTIFY changed)
    Q_PROPERTY(bool restartRequired READ restartRequired NOTIFY changed)

public:
    explicit UpdateSettings(QObject *parent = nullptr);

    QString release() const;
    QString lastCheck() const;
    QString result() const;
    QString failureDetails() const;
    QString progressMessage() const;
    QString progressElapsed() const;
    QString requestError() const { return errorMessage; }
    bool enrolled() const;
    bool busy() const { return !activeProgress.isEmpty() || serviceRunning || process.state() != QProcess::NotRunning; }
    bool restartRequired() const { return kernelChanged; }

    Q_INVOKABLE void checkNow();

Q_SIGNALS:
    void changed();

private:
    void refresh();
    void rememberBusyStart();

    QProcess process;
    QJsonObject lockedInput;
    QJsonObject lastResult;
    QJsonObject activeProgress;
    QDateTime observedBusyAt;
    QString errorMessage;
    bool serviceRunning = false;
    bool kernelChanged = false;
};
