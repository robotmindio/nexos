#include <QApplication>
#include <QAccessible>
#include <QDateTime>
#include <QDialog>
#include <QDialogButtonBox>
#include <QHash>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QIcon>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeySequence>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMessageBox>
#include <QLocale>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QShortcut>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <QWidget>

namespace {

enum ItemRole { ResourceId = Qt::UserRole, Detail, Available, WorkspaceId, TaskId };
enum class Request { List, Open, Forget, Pause, Resume, Delegate, Task, PauseTask, ResumeTask, RevokeTask,
                     AcceptTask, ForgetTask, OpenResult, Backups };

QString activityTime(const QJsonValue &value)
{
    const auto seconds = value.toDouble();
    if (!(seconds > 0 && seconds < 253402300800.0)) {
        return {};
    }
    return QLocale().toString(QDateTime::fromSecsSinceEpoch(static_cast<qint64>(seconds)), QLocale::ShortFormat);
}

QString resourceState(const QJsonObject &item)
{
    if (!item.value("available").toBool()) {
        return QObject::tr("Unavailable");
    }
    if (item.value("changed").toBool()) {
        return QObject::tr("Changed since last seen");
    }
    const auto anchor = item.value("anchor").toObject();
    const int page = anchor.value("page").toInt();
    if (anchor.value("kind") == "pdf-page" && page > 0) {
        return QObject::tr("Page %1").arg(page);
    }
    return {};
}

QString taskState(const QString &state)
{
    QString label = state;
    label.replace('_', ' ');
    if (!label.isEmpty()) {
        label[0] = label[0].toUpper();
    }
    return label;
}

class WorkspacesWindow : public QWidget
{
public:
    WorkspacesWindow()
    {
        resize(760, 450);
        setWindowTitle(tr("Continue Work"));
        setWindowIcon(QIcon::fromTheme("document-open-recent"));

        auto *layout = new QVBoxLayout(this);
        m_tree.setColumnCount(3);
        m_tree.setHeaderLabels({tr("Work"), tr("State"), tr("Last used")});
        m_tree.header()->setSectionResizeMode(0, QHeaderView::Stretch);
        m_tree.header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        m_tree.header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
        m_tree.setUniformRowHeights(true);
        m_tree.setAlternatingRowColors(true);
        m_tree.setAccessibleName(tr("Recent work and tasks"));
        layout->addWidget(&m_tree, 1);

        for (auto *label : {&m_detail, &m_status}) {
            label->setWordWrap(true);
            label->setTextFormat(Qt::PlainText);
            layout->addWidget(label);
        }
        m_detail.setAccessibleName(tr("Selected item details"));
        m_status.setAccessibleName(tr("Workspace status"));
        m_status.setText(tr("Finding recent work…"));

        auto *actions = new QHBoxLayout;
        m_open.setIcon(QIcon::fromTheme("document-open"));
        m_refresh.setIcon(QIcon::fromTheme("view-refresh"));
        m_forget.setToolTip(tr("Remove this item from Continue Work. Its files are kept."));
        actions->addWidget(&m_open);
        actions->addWidget(&m_delegate);
        actions->addWidget(&m_review);
        actions->addWidget(&m_forget);
        actions->addWidget(&m_refresh);
        actions->addStretch();
        actions->addWidget(&m_capture);
        actions->addWidget(&m_backups);
        layout->addLayout(actions);

        connect(&m_tree, &QTreeWidget::currentItemChanged, this, [this] { updateControls(); });
        connect(&m_tree, &QTreeWidget::itemActivated, this, [this](QTreeWidgetItem *item) {
            if (canOpen(item)) {
                send(Request::Open, {item->data(0, ResourceId).toString()});
            } else if (!item->data(0, TaskId).toString().isEmpty()) {
                send(Request::Task, {item->data(0, TaskId).toString()});
            }
        });
        connect(&m_open, &QPushButton::clicked, this, [this] { send(Request::Open, {selected(ResourceId)}); });
        connect(&m_delegate, &QPushButton::clicked, this, [this] { delegate(); });
        connect(&m_review, &QPushButton::clicked, this, [this] { send(Request::Task, {selected(TaskId)}); });
        connect(&m_forget, &QPushButton::clicked, this, [this] { send(Request::Forget, {selected(ResourceId)}); });
        connect(&m_refresh, &QPushButton::clicked, this, [this] { send(Request::List); });
        connect(&m_capture, &QPushButton::clicked, this, [this] {
            send(m_paused ? Request::Resume : Request::Pause);
        });
        connect(&m_backups, &QPushButton::clicked, this, [this] { send(Request::Backups); });
        auto *refreshShortcut = new QShortcut(QKeySequence::Refresh, this);
        connect(refreshShortcut, &QShortcut::activated, this, [this] { send(Request::List); });

        m_timeout.setSingleShot(true);
        connect(&m_timeout, &QTimer::timeout, this, [this] {
            m_timedOut = true;
            m_process.kill();
        });
        connect(&m_process, &QProcess::finished, this, [this](int code, QProcess::ExitStatus status) {
            finished(code, status);
        });
        connect(&m_process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) {
                m_timeout.stop();
                m_busy = false;
                showError(tr("Could not start NexOS Workspaces. %1").arg(m_process.errorString()));
            }
        });

        auto *refreshTimer = new QTimer(this);
        connect(refreshTimer, &QTimer::timeout, this, [this] {
            if (isActiveWindow()) {
                send(Request::List);
            }
        });
        refreshTimer->start(30000);
        m_tree.setFocus();
        updateControls();
        QTimer::singleShot(0, this, [this] { send(Request::List); });
    }

private:
    QTreeWidget m_tree;
    QLabel m_detail;
    QLabel m_status;
    QPushButton m_open{tr("&Open")};
    QPushButton m_delegate{tr("&Delegate…")};
    QPushButton m_review{tr("Review tas&k…")};
    QPushButton m_refresh{tr("Refres&h")};
    QPushButton m_forget{tr("&Forget")};
    QPushButton m_capture{tr("&Pause history")};
    QPushButton m_backups{tr("&Backups…")};
    QProcess m_process;
    QTimer m_timeout;
    QJsonObject m_listing;
    Request m_request = Request::List;
    bool m_loaded = false;
    bool m_paused = false;
    bool m_busy = false;
    bool m_timedOut = false;

    QString selected(ItemRole role) const
    {
        const auto *item = m_tree.currentItem();
        return item ? item->data(0, role).toString() : QString();
    }

    bool canOpen(const QTreeWidgetItem *item) const
    {
        return item && !m_busy && item->data(0, Available).toBool();
    }

    void updateControls()
    {
        const auto *item = m_tree.currentItem();
        m_open.setEnabled(canOpen(item));
        m_delegate.setVisible(item && selected(TaskId).isEmpty());
        m_delegate.setEnabled(!m_busy && !selected(WorkspaceId).isEmpty());
        m_review.setVisible(item && !selected(TaskId).isEmpty());
        m_review.setEnabled(!m_busy);
        m_forget.setEnabled(!m_busy && !selected(ResourceId).isEmpty());
        m_refresh.setEnabled(!m_busy);
        const bool backupsAvailable = m_listing.value("backups_available").toBool();
        const auto backupsHint = backupsAvailable ? tr("Open NexOS Backups in System Settings.")
            : m_loaded ? tr("NexOS Backups is unavailable in this session.")
                       : tr("Checking whether NexOS Backups is available.");
        m_backups.setEnabled(backupsAvailable && !m_busy);
        m_backups.setToolTip(backupsHint);
        m_backups.setAccessibleDescription(backupsHint);
        m_capture.setEnabled(m_loaded && !m_busy);
        m_capture.setText(m_paused ? tr("&Resume history") : tr("&Pause history"));
        m_detail.setText(item ? item->data(0, Detail).toString() : QString());
        m_detail.setVisible(!m_detail.text().isEmpty());
    }

    void send(Request request, const QStringList &arguments = {})
    {
        if (m_busy) {
            return;
        }
        QStringList args;
        switch (request) {
        case Request::List: args = {"list"}; break;
        case Request::Open: args = {"open"}; break;
        case Request::Forget: args = {"forget"}; break;
        case Request::Pause: args = {"pause"}; break;
        case Request::Resume: args = {"resume"}; break;
        case Request::Delegate: args = {"delegate"}; break;
        case Request::Task: args = {"task"}; break;
        case Request::PauseTask: args = {"pause-task"}; break;
        case Request::ResumeTask: args = {"resume-task"}; break;
        case Request::RevokeTask: args = {"revoke-task"}; break;
        case Request::AcceptTask: args = {"accept-task"}; break;
        case Request::ForgetTask: args = {"forget-task"}; break;
        case Request::OpenResult: args = {"open-result"}; break;
        case Request::Backups: args = {"backups"}; break;
        }
        args.append(arguments);
        m_request = request;
        m_busy = true;
        m_timedOut = false;
        updateControls();
        m_timeout.start(8000);
        m_process.start(qEnvironmentVariable("NEXOS_WORKSPACES_CLI", "nexos-workspaces"), args, QIODevice::ReadOnly);
    }

    void finished(int code, QProcess::ExitStatus exitStatus)
    {
        m_timeout.stop();
        m_busy = false;
        const auto output = m_process.readAllStandardOutput();
        const auto errorOutput = m_process.readAllStandardError();
        const auto payload = QJsonDocument::fromJson(output).object();
        if (m_timedOut) {
            showError(tr("NexOS Workspaces did not respond. Refresh to try again."));
        } else if (code || exitStatus != QProcess::NormalExit) {
            QString message = payload.value("error").toString();
            if (message.isEmpty()) {
                message = payload.value("error").toObject().value("message").toString();
            }
            if (message.isEmpty()) {
                message = QString::fromUtf8(errorOutput).trimmed();
            }
            showError(message.left(700));
        } else if (m_request == Request::List) {
            if (!payload.value("groups").isArray()) {
                showError(tr("NexOS Workspaces returned an unreadable list. Refresh to try again."));
                return;
            }
            showListing(payload);
        } else if (m_request == Request::Backups) {
            m_status.setText(tr("Opening NexOS Backups."));
            updateControls();
        } else if (m_request == Request::Open || m_request == Request::OpenResult) {
            m_status.setText(tr("Opening in your application."));
            updateControls();
        } else if (m_request == Request::Delegate || m_request == Request::Task) {
            inspectTask(payload);
            send(Request::List);
        } else if (m_request == Request::ForgetTask) {
            QStringList paths;
            for (const auto &path : payload.value("retained_review_copies").toArray()) {
                paths.append(path.toString());
            }
            if (!paths.isEmpty()) {
                QMessageBox notice(QMessageBox::Information, tr("Review copies kept"),
                                   tr("Review copies that were edited or could not be removed are shown in Details."),
                                   QMessageBox::Ok, this);
                notice.setDetailedText(paths.join(u'\n'));
                notice.exec();
            }
            send(Request::List);
        } else {
            send(Request::List);
        }
    }

    void showError(const QString &message)
    {
        m_status.setText(message.isEmpty() ? tr("The workspace action could not be completed.") : message);
        QAccessibleEvent event(&m_status, QAccessible::Alert);
        QAccessible::updateAccessibility(&event);
        updateControls();
    }

    void showListing(const QJsonObject &listing)
    {
        m_paused = listing.value("paused").toBool();
        const auto sourceState = listing.value("source_status").toString();
        if (sourceState == "disabled") {
            m_status.setText(tr("Desktop history is off in your privacy settings."));
        } else if (sourceState == "unavailable") {
            m_status.setText(tr("Desktop history is temporarily unavailable. Refresh to check again."));
        } else if (m_paused) {
            m_status.setText(tr("History is paused."));
        } else if (listing.value("groups").toArray().isEmpty()) {
            m_status.setText(tr("Open a document as usual. Work reported by your applications will appear here."));
        } else {
            m_status.clear();
        }
        if (m_loaded && m_listing == listing) {
            updateControls();
            return;
        }

        const auto previousResource = selected(ResourceId);
        const auto previousTask = selected(TaskId);
        QHash<QString, QTreeWidgetItem *> headings;
        QTreeWidgetItem *selected = nullptr;
        m_tree.clear();
        for (const auto &entry : listing.value("groups").toArray()) {
            const auto group = entry.toObject();
            auto *heading = new QTreeWidgetItem(&m_tree, {group.value("title").toString()});
            heading->setIcon(0, QIcon::fromTheme("folder"));
            heading->setData(0, Detail, group.value("directory").toString());
            const auto workspace = group.value("id").toString();
            heading->setData(0, WorkspaceId, workspace);
            headings.insert(workspace, heading);
            for (const auto &value : group.value("items").toArray()) {
                const auto resource = value.toObject();
                const auto id = resource.value("id").toString();
                const auto file = resource.value("path").toString();
                auto *item = new QTreeWidgetItem(heading, {resource.value("title").toString(),
                    resourceState(resource), activityTime(resource.value("last_used"))});
                item->setIcon(0, QIcon::fromTheme("text-x-generic"));
                item->setData(0, ResourceId, id);
                item->setData(0, Available, resource.value("available").toBool());
                item->setData(0, WorkspaceId, workspace);
                auto source = resource.value("source").toString();
                if (source == "xdg-recent-documents") {
                    source = tr("Desktop recent documents");
                }
                item->setData(0, Detail, source.isEmpty() ? file : tr("%1\nSource: %2").arg(file, source));
                if (!selected || id == previousResource) {
                    selected = item;
                }
            }
            heading->setExpanded(true);
        }
        QTreeWidgetItem *otherTasks = nullptr;
        QTreeWidgetItem *activeTasks = nullptr;
        for (const auto &value : listing.value("tasks").toArray()) {
            const auto task = value.toObject();
            const auto status = task.value("status").toString();
            auto *heading = headings.value(task.value("workspace_id").toString());
            if (status == "starting" || status == "running") {
                if (!activeTasks) {
                    activeTasks = new QTreeWidgetItem({tr("Active tasks")});
                    m_tree.insertTopLevelItem(0, activeTasks);
                }
                heading = activeTasks;
            } else if (!heading) {
                if (!otherTasks) {
                    otherTasks = new QTreeWidgetItem(&m_tree, {tr("Other tasks")});
                }
                heading = otherTasks;
            }
            auto *item = new QTreeWidgetItem(heading, {task.value("objective").toString(),
                taskState(status)});
            item->setIcon(0, QIcon::fromTheme("view-task"));
            const auto id = task.value("id").toString();
            item->setData(0, TaskId, id);
            if (!selected || id == previousTask) {
                selected = item;
            }
            heading->setExpanded(true);
        }
        if (selected) {
            m_tree.setCurrentItem(selected);
            m_tree.scrollToItem(selected);
        }
        m_listing = listing;
        m_loaded = true;
        updateControls();
    }

    void delegate()
    {
        const auto workspace = selected(WorkspaceId);
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Delegate from this workspace"));
        auto *layout = new QVBoxLayout(&dialog);
        auto *objective = new QLineEdit(&dialog);
        auto *objectiveLabel = new QLabel(tr("&What should the agent do?"), &dialog);
        objectiveLabel->setBuddy(objective);
        layout->addWidget(objectiveLabel);
        layout->addWidget(objective);
        auto *inputs = new QListWidget(&dialog);
        inputs->setAccessibleName(tr("Files the agent can read"));
        auto *inputLabel = new QLabel(tr("&Choose the files the agent can read"), &dialog);
        inputLabel->setBuddy(inputs);
        layout->addWidget(inputLabel);
        layout->addWidget(inputs);
        for (const auto &value : m_listing.value("groups").toArray()) {
            const auto group = value.toObject();
            if (group.value("id").toString() != workspace) {
                continue;
            }
            for (const auto &entry : group.value("items").toArray()) {
                const auto resource = entry.toObject();
                if (!resource.value("available").toBool()) {
                    continue;
                }
                const auto id = resource.value("id").toString();
                auto *item = new QListWidgetItem(resource.value("path").toString(), inputs);
                item->setData(Qt::UserRole, id);
                item->setCheckState(id == selected(ResourceId) ? Qt::Checked : Qt::Unchecked);
            }
        }
        auto *scope = new QLabel(tr("The agent can read the selected revisions and return separate results for review. Network access is disabled."), &dialog);
        scope->setWordWrap(true);
        layout->addWidget(scope);
        auto *buttons = new QDialogButtonBox(QDialogButtonBox::Cancel, &dialog);
        auto *create = buttons->addButton(tr("Create &task"), QDialogButtonBox::AcceptRole);
        const auto update = [objective, inputs, create] {
            bool chosen = false;
            for (int index = 0; index < inputs->count(); ++index) {
                chosen = chosen || inputs->item(index)->checkState() == Qt::Checked;
            }
            create->setEnabled(chosen && !objective->text().trimmed().isEmpty());
        };
        connect(objective, &QLineEdit::textChanged, &dialog, update);
        connect(inputs, &QListWidget::itemChanged, &dialog, update);
        connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
        layout->addWidget(buttons);
        update();
        dialog.resize(570, 330);
        if (dialog.exec() != QDialog::Accepted) {
            return;
        }
        QStringList args{workspace, QStringLiteral("--objective=") + objective->text().trimmed()};
        for (int index = 0; index < inputs->count(); ++index) {
            const auto *item = inputs->item(index);
            if (item->checkState() == Qt::Checked) {
                args.append({"--input", item->data(Qt::UserRole).toString()});
            }
        }
        send(Request::Delegate, args);
    }

    void inspectTask(const QJsonObject &task)
    {
        const auto id = task.value("id").toString();
        if (id.isEmpty()) {
            showError(tr("NexOS Workspaces returned an unreadable task."));
            return;
        }
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Review task"));
        auto *layout = new QVBoxLayout(&dialog);
        auto *summary = new QLabel(&dialog);
        summary->setTextFormat(Qt::PlainText);
        summary->setWordWrap(true);
        const auto status = task.value("status").toString();
        const auto objective = task.value("objective").toString();
        const auto reviewRevision = task.value("review_revision").toString();
        const bool reviewing = status == "review";
        const bool live = status == "starting" || status == "running";
        layout->addWidget(summary);
        auto *objectiveInput = new QLineEdit(objective, &dialog);
        auto *objectiveLabel = new QLabel(tr("&Objective"), &dialog);
        objectiveLabel->setBuddy(objectiveInput);
        const bool editable = status == "ready" || status == "paused" || status == "review";
        objectiveInput->setReadOnly(!editable);
        layout->addWidget(objectiveLabel);
        layout->addWidget(objectiveInput);
        auto *files = new QTreeWidget(&dialog);
        files->setAccessibleName(tr("Task inputs and results"));
        files->setHeaderLabels({tr("File"), tr("Revision"), tr("State")});
        files->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        files->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        auto *inputGroup = new QTreeWidgetItem(files, {tr("Current task inputs")});
        for (const auto &value : task.value("inputs").toArray()) {
            const auto input = value.toObject();
            const auto state = input.value("current").toBool() ? tr("Current") : tr("Original changed or unavailable");
            new QTreeWidgetItem(inputGroup, {input.value("title").toString(), input.value("revision").toString(), state});
        }
        auto *resultGroup = new QTreeWidgetItem(files, {tr("Results")});
        for (const auto &value : task.value("results").toArray()) {
            const auto result = value.toObject();
            const auto savedObjective = result.value("objective");
            const bool currentRun = result.value("generation") == task.value("generation");
            const auto objectiveState = !savedObjective.isString() ? tr("Objective unavailable")
                : currentRun ? tr("Current run") : tr("Earlier run");
            auto *item = new QTreeWidgetItem(resultGroup, {result.value("name").toString(),
                result.value("revision").toString(), objectiveState});
            item->setData(0, ResourceId, result.value("id").toString());
            const auto detail = savedObjective.isString() ? tr("Result objective\n%1").arg(savedObjective.toString())
                : tr("The objective used for this result is unavailable.");
            item->setData(0, Detail, detail);
            for (const auto &entry : result.value("inputs").toArray()) {
                const auto input = entry.toObject();
                auto *child = new QTreeWidgetItem(item, {input.value("title").toString(),
                    input.value("revision").toString(), tr("Input used")});
                child->setData(0, Detail, detail);
            }
        }
        files->expandAll();
        layout->addWidget(files);
        auto *resultObjective = new QPlainTextEdit(&dialog);
        resultObjective->setAccessibleName(tr("Result objective"));
        resultObjective->setReadOnly(true);
        resultObjective->setMaximumHeight(80);
        resultObjective->hide();
        layout->addWidget(resultObjective);
        auto *identifier = new QLabel(tr("Task ID: %1").arg(id), &dialog);
        identifier->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        identifier->setFocusPolicy(Qt::StrongFocus);
        layout->addWidget(identifier);

        auto *buttons = new QDialogButtonBox(QDialogButtonBox::Close, &dialog);
        auto *open = buttons->addButton(tr("&Open result"), QDialogButtonBox::ActionRole);
        auto *pause = buttons->addButton(tr("&Pause task"), QDialogButtonBox::ActionRole);
        auto *resume = buttons->addButton(status == "paused" ? tr("&Resume task") : tr("Refresh &inputs"), QDialogButtonBox::ActionRole);
        auto *revoke = buttons->addButton(tr("Re&voke access"), QDialogButtonBox::ActionRole);
        auto *accept = buttons->addButton(tr("&Accept results"), QDialogButtonBox::ActionRole);
        auto *forgetTask = buttons->addButton(tr("Remove &task history"), QDialogButtonBox::ActionRole);
        open->setEnabled(false);
        open->setVisible(resultGroup->childCount() > 0);
        pause->setVisible(live || status == "ready");
        resume->setVisible(editable);
        revoke->setVisible(live || status == "ready" || status == "paused");
        accept->setVisible(reviewing);
        forgetTask->setVisible(!live);
        const auto updateReview = [summary, resume, accept, status, objective, reviewRevision, editable, reviewing](const QString &text) {
            resume->setEnabled(editable && !text.trimmed().isEmpty());
            accept->setEnabled(reviewing && !reviewRevision.isEmpty() && text == objective);
            auto message = taskState(status);
            if (reviewing && reviewRevision.isEmpty()) {
                message += tr("\nThis review snapshot is unavailable. Reopen the task to refresh it.");
            } else if (reviewing && text != objective) {
                message += tr("\nRefresh inputs to save the edited objective before starting a new run.");
            }
            summary->setText(message);
        };
        connect(objectiveInput, &QLineEdit::textChanged, &dialog, updateReview);
        updateReview(objectiveInput->text());
        connect(files, &QTreeWidget::currentItemChanged, &dialog, [open, resultObjective](QTreeWidgetItem *current) {
            open->setEnabled(current && !current->data(0, ResourceId).toString().isEmpty());
            const auto detail = current ? current->data(0, Detail).toString() : QString();
            resultObjective->setPlainText(detail);
            resultObjective->setVisible(!detail.isEmpty());
        });
        if (resultGroup->childCount() > 0) {
            files->setCurrentItem(resultGroup->child(0));
        }
        connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
        connect(open, &QPushButton::clicked, &dialog, [this, &dialog, files, id] {
            const auto result = files->currentItem()->data(0, ResourceId).toString();
            dialog.accept();
            send(Request::OpenResult, {id, result});
        });
        connect(resume, &QPushButton::clicked, &dialog, [this, &dialog, id, objective, objectiveInput] {
            QStringList args{id};
            if (objectiveInput->text().trimmed() != objective) {
                args.append(QStringLiteral("--objective=") + objectiveInput->text().trimmed());
            }
            dialog.accept();
            send(Request::ResumeTask, args);
        });
        connect(forgetTask, &QPushButton::clicked, &dialog, [this, &dialog, id] {
            if (QMessageBox::question(&dialog, tr("Remove task history"),
                    tr("Remove this task, its recorded inputs and results, and unmodified review copies? Edited copies and original files are kept."),
                    QMessageBox::Yes | QMessageBox::No, QMessageBox::No) == QMessageBox::Yes) {
                dialog.accept();
                send(Request::ForgetTask, {id});
            }
        });
        for (const auto &action : {std::pair{pause, Request::PauseTask},
                                  std::pair{revoke, Request::RevokeTask}}) {
            connect(action.first, &QPushButton::clicked, &dialog, [this, &dialog, request = action.second, id] {
                dialog.accept();
                send(request, {id});
            });
        }
        connect(accept, &QPushButton::clicked, &dialog, [this, &dialog, id, reviewRevision] {
            dialog.accept();
            send(Request::AcceptTask, {id, "--review", reviewRevision});
        });
        layout->addWidget(buttons);
        dialog.resize(620, 410);
        updateControls();
        dialog.exec();
    }

};

} // namespace

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    QCoreApplication::setApplicationName("nexos-workspaces-ui");
    QApplication::setDesktopFileName("io.robotmind.nexos.workspaces");
    WorkspacesWindow window;
    window.show();
    return app.exec();
}
