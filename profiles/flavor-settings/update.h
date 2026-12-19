#pragma once

#include <QJsonObject>
#include <QObject>
#include <QProcess>

class UpdateSettings : public QObject
{
    Q_OBJECT
    Q_PROPERTY(QString release READ release NOTIFY changed)
    Q_PROPERTY(QString lastCheck READ lastCheck NOTIFY changed)
    Q_PROPERTY(QString result READ result NOTIFY changed)
    Q_PROPERTY(QString requestError READ requestError NOTIFY changed)
    Q_PROPERTY(bool enrolled READ enrolled NOTIFY changed)
    Q_PROPERTY(bool busy READ busy NOTIFY changed)
    Q_PROPERTY(bool restartRequired READ restartRequired NOTIFY changed)

public:
    explicit UpdateSettings(QObject *parent = nullptr);

    QString release() const;
    QString lastCheck() const;
    QString result() const;
    QString requestError() const { return errorMessage; }
    bool enrolled() const;
    bool busy() const { return serviceRunning || process.state() != QProcess::NotRunning; }
    bool restartRequired() const { return kernelChanged; }

    Q_INVOKABLE void checkNow();

Q_SIGNALS:
    void changed();

private:
    void refresh();

    QProcess process;
    QJsonObject lockedInput;
    QJsonObject lastResult;
    QString errorMessage;
    bool serviceRunning = false;
    bool kernelChanged = false;
};
