# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'source_dialog.ui'
##
## Created by: Qt User Interface Compiler version 6.11.2
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QButtonGroup,
    QComboBox, QDialog, QDialogButtonBox, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QRadioButton, QSizePolicy,
    QSpacerItem, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

class Ui_SourceDialog(object):
    def setupUi(self, SourceDialog):
        if not SourceDialog.objectName():
            SourceDialog.setObjectName(u"SourceDialog")
        SourceDialog.resize(680, 480)
        SourceDialog.setMinimumSize(QSize(640, 0))
        self.verticalLayout_source = QVBoxLayout(SourceDialog)
        self.verticalLayout_source.setObjectName(u"verticalLayout_source")
        self.horizontalLayout_sourceChoice = QHBoxLayout()
        self.horizontalLayout_sourceChoice.setObjectName(u"horizontalLayout_sourceChoice")
        self.pushButton_choiceCommit = QPushButton(SourceDialog)
        self.buttonGroup_sourceChoice = QButtonGroup(SourceDialog)
        self.buttonGroup_sourceChoice.setObjectName(u"buttonGroup_sourceChoice")
        self.buttonGroup_sourceChoice.addButton(self.pushButton_choiceCommit)
        self.pushButton_choiceCommit.setObjectName(u"pushButton_choiceCommit")
        self.pushButton_choiceCommit.setCheckable(True)
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sizePolicy.setHorizontalStretch(0)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.pushButton_choiceCommit.sizePolicy().hasHeightForWidth())
        self.pushButton_choiceCommit.setSizePolicy(sizePolicy)

        self.horizontalLayout_sourceChoice.addWidget(self.pushButton_choiceCommit)

        self.pushButton_choiceManual = QPushButton(SourceDialog)
        self.buttonGroup_sourceChoice.addButton(self.pushButton_choiceManual)
        self.pushButton_choiceManual.setObjectName(u"pushButton_choiceManual")
        self.pushButton_choiceManual.setCheckable(True)
        sizePolicy.setHeightForWidth(self.pushButton_choiceManual.sizePolicy().hasHeightForWidth())
        self.pushButton_choiceManual.setSizePolicy(sizePolicy)

        self.horizontalLayout_sourceChoice.addWidget(self.pushButton_choiceManual)

        self.pushButton_choiceLocal = QPushButton(SourceDialog)
        self.buttonGroup_sourceChoice.addButton(self.pushButton_choiceLocal)
        self.pushButton_choiceLocal.setObjectName(u"pushButton_choiceLocal")
        self.pushButton_choiceLocal.setCheckable(True)
        sizePolicy.setHeightForWidth(self.pushButton_choiceLocal.sizePolicy().hasHeightForWidth())
        self.pushButton_choiceLocal.setSizePolicy(sizePolicy)

        self.horizontalLayout_sourceChoice.addWidget(self.pushButton_choiceLocal)

        self.horizontalLayout_sourceChoice.setStretch(0, 1)
        self.horizontalLayout_sourceChoice.setStretch(1, 1)
        self.horizontalLayout_sourceChoice.setStretch(2, 1)

        self.verticalLayout_source.addLayout(self.horizontalLayout_sourceChoice)

        self.widget_build = QWidget(SourceDialog)
        self.widget_build.setObjectName(u"widget_build")
        self.horizontalLayout_build = QHBoxLayout(self.widget_build)
        self.horizontalLayout_build.setObjectName(u"horizontalLayout_build")
        self.horizontalLayout_build.setContentsMargins(0, 0, 0, 0)
        self.label_buildCaption = QLabel(self.widget_build)
        self.label_buildCaption.setObjectName(u"label_buildCaption")

        self.horizontalLayout_build.addWidget(self.label_buildCaption)

        self.comboBox_build = QComboBox(self.widget_build)
        self.comboBox_build.setObjectName(u"comboBox_build")
        sizePolicy.setHeightForWidth(self.comboBox_build.sizePolicy().hasHeightForWidth())
        self.comboBox_build.setSizePolicy(sizePolicy)

        self.horizontalLayout_build.addWidget(self.comboBox_build)


        self.verticalLayout_source.addWidget(self.widget_build)

        self.stackedWidget_source = QStackedWidget(SourceDialog)
        self.stackedWidget_source.setObjectName(u"stackedWidget_source")
        self.page_commit = QWidget()
        self.page_commit.setObjectName(u"page_commit")
        self.gridLayout_commit = QGridLayout(self.page_commit)
        self.gridLayout_commit.setObjectName(u"gridLayout_commit")
        self.label_repoCaption = QLabel(self.page_commit)
        self.label_repoCaption.setObjectName(u"label_repoCaption")

        self.gridLayout_commit.addWidget(self.label_repoCaption, 0, 0, 1, 1)

        self.lineEdit_repo = QLineEdit(self.page_commit)
        self.lineEdit_repo.setObjectName(u"lineEdit_repo")

        self.gridLayout_commit.addWidget(self.lineEdit_repo, 0, 1, 1, 1)

        self.pushButton_browseRepo = QPushButton(self.page_commit)
        self.pushButton_browseRepo.setObjectName(u"pushButton_browseRepo")

        self.gridLayout_commit.addWidget(self.pushButton_browseRepo, 0, 2, 1, 1)

        self.label_checkedOutCaption = QLabel(self.page_commit)
        self.label_checkedOutCaption.setObjectName(u"label_checkedOutCaption")

        self.gridLayout_commit.addWidget(self.label_checkedOutCaption, 1, 0, 1, 1)

        self.label_checkoutState = QLabel(self.page_commit)
        self.label_checkoutState.setObjectName(u"label_checkoutState")

        self.gridLayout_commit.addWidget(self.label_checkoutState, 1, 1, 1, 2)

        self.label_pipelineCaption = QLabel(self.page_commit)
        self.label_pipelineCaption.setObjectName(u"label_pipelineCaption")

        self.gridLayout_commit.addWidget(self.label_pipelineCaption, 2, 0, 1, 1)

        self.label_pipeline = QLabel(self.page_commit)
        self.label_pipeline.setObjectName(u"label_pipeline")

        self.gridLayout_commit.addWidget(self.label_pipeline, 2, 1, 1, 2)

        self.line_checkout = QFrame(self.page_commit)
        self.line_checkout.setObjectName(u"line_checkout")
        self.line_checkout.setFrameShape(QFrame.Shape.HLine)
        self.line_checkout.setFrameShadow(QFrame.Shadow.Sunken)

        self.gridLayout_commit.addWidget(self.line_checkout, 3, 0, 1, 3)

        self.label_branchCaption = QLabel(self.page_commit)
        self.label_branchCaption.setObjectName(u"label_branchCaption")

        self.gridLayout_commit.addWidget(self.label_branchCaption, 4, 0, 1, 1)

        self.comboBox_branch = QComboBox(self.page_commit)
        self.comboBox_branch.setObjectName(u"comboBox_branch")
        self.comboBox_branch.setEditable(True)
        self.comboBox_branch.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)

        self.gridLayout_commit.addWidget(self.comboBox_branch, 4, 1, 1, 1)

        self.pushButton_fetch = QPushButton(self.page_commit)
        self.pushButton_fetch.setObjectName(u"pushButton_fetch")

        self.gridLayout_commit.addWidget(self.pushButton_fetch, 4, 2, 1, 1)

        self.tableWidget_commits = QTableWidget(self.page_commit)
        if (self.tableWidget_commits.columnCount() < 3):
            self.tableWidget_commits.setColumnCount(3)
        __qtablewidgetitem = QTableWidgetItem()
        self.tableWidget_commits.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tableWidget_commits.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tableWidget_commits.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        self.tableWidget_commits.setObjectName(u"tableWidget_commits")
        self.tableWidget_commits.setMinimumSize(QSize(0, 170))
        self.tableWidget_commits.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tableWidget_commits.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tableWidget_commits.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableWidget_commits.setWordWrap(False)
        self.tableWidget_commits.verticalHeader().setVisible(False)

        self.gridLayout_commit.addWidget(self.tableWidget_commits, 5, 0, 1, 3)

        self.horizontalLayout_checkoutButtons = QHBoxLayout()
        self.horizontalLayout_checkoutButtons.setObjectName(u"horizontalLayout_checkoutButtons")
        self.label_checkoutStatus = QLabel(self.page_commit)
        self.label_checkoutStatus.setObjectName(u"label_checkoutStatus")

        self.horizontalLayout_checkoutButtons.addWidget(self.label_checkoutStatus)

        self.horizontalSpacer_checkoutButtons = QSpacerItem(20, 10, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_checkoutButtons.addItem(self.horizontalSpacer_checkoutButtons)

        self.pushButton_checkout = QPushButton(self.page_commit)
        self.pushButton_checkout.setObjectName(u"pushButton_checkout")

        self.horizontalLayout_checkoutButtons.addWidget(self.pushButton_checkout)


        self.gridLayout_commit.addLayout(self.horizontalLayout_checkoutButtons, 6, 0, 1, 3)

        self.gridLayout_commit.setColumnStretch(1, 1)
        self.stackedWidget_source.addWidget(self.page_commit)
        self.page_manual = QWidget()
        self.page_manual.setObjectName(u"page_manual")
        self.verticalLayout_manual = QVBoxLayout(self.page_manual)
        self.verticalLayout_manual.setObjectName(u"verticalLayout_manual")
        self.horizontalLayout_project = QHBoxLayout()
        self.horizontalLayout_project.setObjectName(u"horizontalLayout_project")
        self.label_projectCaption = QLabel(self.page_manual)
        self.label_projectCaption.setObjectName(u"label_projectCaption")

        self.horizontalLayout_project.addWidget(self.label_projectCaption)

        self.lineEdit_project = QLineEdit(self.page_manual)
        self.lineEdit_project.setObjectName(u"lineEdit_project")

        self.horizontalLayout_project.addWidget(self.lineEdit_project)


        self.verticalLayout_manual.addLayout(self.horizontalLayout_project)

        self.horizontalLayout_findMode = QHBoxLayout()
        self.horizontalLayout_findMode.setObjectName(u"horizontalLayout_findMode")
        self.radioButton_findRef = QRadioButton(self.page_manual)
        self.radioButton_findRef.setObjectName(u"radioButton_findRef")
        self.radioButton_findRef.setChecked(True)

        self.horizontalLayout_findMode.addWidget(self.radioButton_findRef)

        self.radioButton_findCommit = QRadioButton(self.page_manual)
        self.radioButton_findCommit.setObjectName(u"radioButton_findCommit")

        self.horizontalLayout_findMode.addWidget(self.radioButton_findCommit)


        self.verticalLayout_manual.addLayout(self.horizontalLayout_findMode)

        self.stackedWidget_find = QStackedWidget(self.page_manual)
        self.stackedWidget_find.setObjectName(u"stackedWidget_find")
        self.page_findRef = QWidget()
        self.page_findRef.setObjectName(u"page_findRef")
        self.horizontalLayout_findRef = QHBoxLayout(self.page_findRef)
        self.horizontalLayout_findRef.setObjectName(u"horizontalLayout_findRef")
        self.comboBox_ref = QComboBox(self.page_findRef)
        self.comboBox_ref.setObjectName(u"comboBox_ref")
        self.comboBox_ref.setEditable(True)
        self.comboBox_ref.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        sizePolicy.setHeightForWidth(self.comboBox_ref.sizePolicy().hasHeightForWidth())
        self.comboBox_ref.setSizePolicy(sizePolicy)

        self.horizontalLayout_findRef.addWidget(self.comboBox_ref)

        self.pushButton_refreshRefs = QPushButton(self.page_findRef)
        self.pushButton_refreshRefs.setObjectName(u"pushButton_refreshRefs")

        self.horizontalLayout_findRef.addWidget(self.pushButton_refreshRefs)

        self.stackedWidget_find.addWidget(self.page_findRef)
        self.page_findCommit = QWidget()
        self.page_findCommit.setObjectName(u"page_findCommit")
        self.horizontalLayout_findCommit = QHBoxLayout(self.page_findCommit)
        self.horizontalLayout_findCommit.setObjectName(u"horizontalLayout_findCommit")
        self.lineEdit_commitHash = QLineEdit(self.page_findCommit)
        self.lineEdit_commitHash.setObjectName(u"lineEdit_commitHash")

        self.horizontalLayout_findCommit.addWidget(self.lineEdit_commitHash)

        self.pushButton_findCommit = QPushButton(self.page_findCommit)
        self.pushButton_findCommit.setObjectName(u"pushButton_findCommit")

        self.horizontalLayout_findCommit.addWidget(self.pushButton_findCommit)

        self.stackedWidget_find.addWidget(self.page_findCommit)

        self.verticalLayout_manual.addWidget(self.stackedWidget_find)

        self.label_findResult = QLabel(self.page_manual)
        self.label_findResult.setObjectName(u"label_findResult")
        self.label_findResult.setWordWrap(True)

        self.verticalLayout_manual.addWidget(self.label_findResult)

        self.tableWidget_jobs = QTableWidget(self.page_manual)
        if (self.tableWidget_jobs.columnCount() < 3):
            self.tableWidget_jobs.setColumnCount(3)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tableWidget_jobs.setHorizontalHeaderItem(0, __qtablewidgetitem3)
        __qtablewidgetitem4 = QTableWidgetItem()
        self.tableWidget_jobs.setHorizontalHeaderItem(1, __qtablewidgetitem4)
        __qtablewidgetitem5 = QTableWidgetItem()
        self.tableWidget_jobs.setHorizontalHeaderItem(2, __qtablewidgetitem5)
        self.tableWidget_jobs.setObjectName(u"tableWidget_jobs")
        self.tableWidget_jobs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tableWidget_jobs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tableWidget_jobs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableWidget_jobs.horizontalHeader().setStretchLastSection(True)
        self.tableWidget_jobs.verticalHeader().setVisible(False)

        self.verticalLayout_manual.addWidget(self.tableWidget_jobs)

        self.stackedWidget_source.addWidget(self.page_manual)
        self.page_local = QWidget()
        self.page_local.setObjectName(u"page_local")
        self.horizontalLayout_local = QHBoxLayout(self.page_local)
        self.horizontalLayout_local.setObjectName(u"horizontalLayout_local")
        self.lineEdit_localFile = QLineEdit(self.page_local)
        self.lineEdit_localFile.setObjectName(u"lineEdit_localFile")

        self.horizontalLayout_local.addWidget(self.lineEdit_localFile)

        self.pushButton_browseLocal = QPushButton(self.page_local)
        self.pushButton_browseLocal.setObjectName(u"pushButton_browseLocal")

        self.horizontalLayout_local.addWidget(self.pushButton_browseLocal)

        self.stackedWidget_source.addWidget(self.page_local)
        self.page_workspace = QWidget()
        self.page_workspace.setObjectName(u"page_workspace")
        self.verticalLayout_workspace = QVBoxLayout(self.page_workspace)
        self.verticalLayout_workspace.setObjectName(u"verticalLayout_workspace")
        self.label_workspaceFile = QLabel(self.page_workspace)
        self.label_workspaceFile.setObjectName(u"label_workspaceFile")
        self.label_workspaceFile.setWordWrap(True)

        self.verticalLayout_workspace.addWidget(self.label_workspaceFile)

        self.stackedWidget_source.addWidget(self.page_workspace)

        self.verticalLayout_source.addWidget(self.stackedWidget_source)

        self.label_sourceError = QLabel(SourceDialog)
        self.label_sourceError.setObjectName(u"label_sourceError")
        self.label_sourceError.setVisible(False)
        self.label_sourceError.setWordWrap(True)

        self.verticalLayout_source.addWidget(self.label_sourceError)

        self.buttonBox_source = QDialogButtonBox(SourceDialog)
        self.buttonBox_source.setObjectName(u"buttonBox_source")
        self.buttonBox_source.setStandardButtons(QDialogButtonBox.StandardButton.Cancel|QDialogButtonBox.StandardButton.Ok)

        self.verticalLayout_source.addWidget(self.buttonBox_source)


        self.retranslateUi(SourceDialog)

        QMetaObject.connectSlotsByName(SourceDialog)
    # setupUi

    def retranslateUi(self, SourceDialog):
        SourceDialog.setWindowTitle(QCoreApplication.translate("SourceDialog", u"Choose source", None))
        self.pushButton_choiceCommit.setText(QCoreApplication.translate("SourceDialog", u"From checked-out commit", None))
        self.pushButton_choiceManual.setText(QCoreApplication.translate("SourceDialog", u"Manual", None))
        self.pushButton_choiceLocal.setText(QCoreApplication.translate("SourceDialog", u"Local", None))
        self.label_buildCaption.setText(QCoreApplication.translate("SourceDialog", u"Build variant", None))
        self.label_repoCaption.setText(QCoreApplication.translate("SourceDialog", u"Repository", None))
        self.pushButton_browseRepo.setText(QCoreApplication.translate("SourceDialog", u"Browse\u2026", None))
        self.label_checkedOutCaption.setText(QCoreApplication.translate("SourceDialog", u"Checked out", None))
        self.label_checkoutState.setText(QCoreApplication.translate("SourceDialog", u"-", None))
        self.label_pipelineCaption.setText(QCoreApplication.translate("SourceDialog", u"Pipeline", None))
        self.label_pipeline.setText(QCoreApplication.translate("SourceDialog", u"-", None))
        self.label_branchCaption.setText(QCoreApplication.translate("SourceDialog", u"Branch", None))
#if QT_CONFIG(tooltip)
        self.comboBox_branch.setToolTip(QCoreApplication.translate("SourceDialog", u"Local branches and branches on the remote. Type part of a name to narrow the list.", None))
#endif // QT_CONFIG(tooltip)
        self.pushButton_fetch.setText(QCoreApplication.translate("SourceDialog", u"Fetch", None))
#if QT_CONFIG(tooltip)
        self.pushButton_fetch.setToolTip(QCoreApplication.translate("SourceDialog", u"git fetch --prune: update the remote branches. Changes nothing in your working tree.", None))
#endif // QT_CONFIG(tooltip)
        ___qtablewidgetitem = self.tableWidget_commits.horizontalHeaderItem(0)
        ___qtablewidgetitem.setText(QCoreApplication.translate("SourceDialog", u"Commit", None))
        ___qtablewidgetitem1 = self.tableWidget_commits.horizontalHeaderItem(1)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("SourceDialog", u"Message", None))
        ___qtablewidgetitem2 = self.tableWidget_commits.horizontalHeaderItem(2)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("SourceDialog", u"Pipeline", None))
        self.label_checkoutStatus.setText("")
        self.pushButton_checkout.setText(QCoreApplication.translate("SourceDialog", u"Checkout", None))
#if QT_CONFIG(tooltip)
        self.pushButton_checkout.setToolTip(QCoreApplication.translate("SourceDialog", u"Runs at once: Cancel does not undo a checkout. Refused while the repository has local changes.", None))
#endif // QT_CONFIG(tooltip)
        self.label_projectCaption.setText(QCoreApplication.translate("SourceDialog", u"Project", None))
        self.radioButton_findRef.setText(QCoreApplication.translate("SourceDialog", u"Branch / tag", None))
        self.radioButton_findCommit.setText(QCoreApplication.translate("SourceDialog", u"Commit", None))
        self.pushButton_refreshRefs.setText(QCoreApplication.translate("SourceDialog", u"Refresh", None))
        self.lineEdit_commitHash.setPlaceholderText(QCoreApplication.translate("SourceDialog", u"Commit hash", None))
        self.pushButton_findCommit.setText(QCoreApplication.translate("SourceDialog", u"Find", None))
        self.label_findResult.setText("")
        ___qtablewidgetitem3 = self.tableWidget_jobs.horizontalHeaderItem(0)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("SourceDialog", u"Job", None))
        ___qtablewidgetitem4 = self.tableWidget_jobs.horizontalHeaderItem(1)
        ___qtablewidgetitem4.setText(QCoreApplication.translate("SourceDialog", u"Commit", None))
        ___qtablewidgetitem5 = self.tableWidget_jobs.horizontalHeaderItem(2)
        ___qtablewidgetitem5.setText(QCoreApplication.translate("SourceDialog", u"Finished", None))
        self.pushButton_browseLocal.setText(QCoreApplication.translate("SourceDialog", u"Browse\u2026", None))
        self.label_workspaceFile.setText("")
        self.label_sourceError.setText("")
    # retranslateUi

