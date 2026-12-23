# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'main_window.ui'
##
## Created by: Qt User Interface Compiler version 6.11.2
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QAction, QBrush, QColor, QConicalGradient,
    QCursor, QFont, QFontDatabase, QGradient,
    QIcon, QImage, QKeySequence, QLinearGradient,
    QPainter, QPalette, QPixmap, QRadialGradient,
    QTransform)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMenu, QMenuBar, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSpacerItem,
    QStatusBar, QTabWidget, QTableWidget, QTableWidgetItem,
    QToolButton, QVBoxLayout, QWidget)

class Ui_MainWindow(object):
    def setupUi(self, MainWindow):
        if not MainWindow.objectName():
            MainWindow.setObjectName(u"MainWindow")
        MainWindow.resize(1280, 860)
        self.action_exportBundle = QAction(MainWindow)
        self.action_exportBundle.setObjectName(u"action_exportBundle")
        self.action_openHistory = QAction(MainWindow)
        self.action_openHistory.setObjectName(u"action_openHistory")
        self.action_openLogFolder = QAction(MainWindow)
        self.action_openLogFolder.setObjectName(u"action_openLogFolder")
        self.action_openDownloadFolder = QAction(MainWindow)
        self.action_openDownloadFolder.setObjectName(u"action_openDownloadFolder")
        self.action_exit = QAction(MainWindow)
        self.action_exit.setObjectName(u"action_exit")
        self.action_darkMode = QAction(MainWindow)
        self.action_darkMode.setObjectName(u"action_darkMode")
        self.action_darkMode.setCheckable(True)
        self.action_tabFlash = QAction(MainWindow)
        self.action_tabFlash.setObjectName(u"action_tabFlash")
        self.action_tabSetting = QAction(MainWindow)
        self.action_tabSetting.setObjectName(u"action_tabSetting")
        self.action_testGitlab = QAction(MainWindow)
        self.action_testGitlab.setObjectName(u"action_testGitlab")
        self.action_checkCores = QAction(MainWindow)
        self.action_checkCores.setObjectName(u"action_checkCores")
        self.action_restoreFiles = QAction(MainWindow)
        self.action_restoreFiles.setObjectName(u"action_restoreFiles")
        self.action_powerCycle = QAction(MainWindow)
        self.action_powerCycle.setObjectName(u"action_powerCycle")
        self.action_jtagConnect = QAction(MainWindow)
        self.action_jtagConnect.setObjectName(u"action_jtagConnect")
        self.action_jtagDisconnect = QAction(MainWindow)
        self.action_jtagDisconnect.setObjectName(u"action_jtagDisconnect")
        self.action_refreshInstances = QAction(MainWindow)
        self.action_refreshInstances.setObjectName(u"action_refreshInstances")
        self.action_userGuide = QAction(MainWindow)
        self.action_userGuide.setObjectName(u"action_userGuide")
        self.action_about = QAction(MainWindow)
        self.action_about.setObjectName(u"action_about")
        self.centralWidget_main = QWidget(MainWindow)
        self.centralWidget_main.setObjectName(u"centralWidget_main")
        self.verticalLayout_main = QVBoxLayout(self.centralWidget_main)
        self.verticalLayout_main.setObjectName(u"verticalLayout_main")
        self.horizontalLayout_flashHeader = QHBoxLayout()
        self.horizontalLayout_flashHeader.setObjectName(u"horizontalLayout_flashHeader")
        self.pushButton_flash = QPushButton(self.centralWidget_main)
        self.pushButton_flash.setObjectName(u"pushButton_flash")
        self.pushButton_flash.setMinimumSize(QSize(90, 70))
        self.pushButton_flash.setMaximumSize(QSize(90, 70))

        self.horizontalLayout_flashHeader.addWidget(self.pushButton_flash)

        self.pushButton_loadWinidea = QPushButton(self.centralWidget_main)
        self.pushButton_loadWinidea.setObjectName(u"pushButton_loadWinidea")
        self.pushButton_loadWinidea.setMinimumSize(QSize(90, 70))
        self.pushButton_loadWinidea.setMaximumSize(QSize(90, 70))

        self.horizontalLayout_flashHeader.addWidget(self.pushButton_loadWinidea)

        self.verticalLayout_flashProgress = QVBoxLayout()
        self.verticalLayout_flashProgress.setObjectName(u"verticalLayout_flashProgress")
        self.horizontalLayout_progressRow = QHBoxLayout()
        self.horizontalLayout_progressRow.setObjectName(u"horizontalLayout_progressRow")
        self.progressBar_flash = QProgressBar(self.centralWidget_main)
        self.progressBar_flash.setObjectName(u"progressBar_flash")
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sizePolicy.setHorizontalStretch(1)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.progressBar_flash.sizePolicy().hasHeightForWidth())
        self.progressBar_flash.setSizePolicy(sizePolicy)
        self.progressBar_flash.setMinimumSize(QSize(0, 20))
        self.progressBar_flash.setMaximumSize(QSize(16777215, 20))
        self.progressBar_flash.setValue(0)
        self.progressBar_flash.setTextVisible(False)

        self.horizontalLayout_progressRow.addWidget(self.progressBar_flash)

        self.label_flashStats = QLabel(self.centralWidget_main)
        self.label_flashStats.setObjectName(u"label_flashStats")
        self.label_flashStats.setMinimumSize(QSize(280, 0))

        self.horizontalLayout_progressRow.addWidget(self.label_flashStats)


        self.verticalLayout_flashProgress.addLayout(self.horizontalLayout_progressRow)

        self.label_step = QLabel(self.centralWidget_main)
        self.label_step.setObjectName(u"label_step")

        self.verticalLayout_flashProgress.addWidget(self.label_step)


        self.horizontalLayout_flashHeader.addLayout(self.verticalLayout_flashProgress)


        self.verticalLayout_main.addLayout(self.horizontalLayout_flashHeader)

        self.frame_bench = QFrame(self.centralWidget_main)
        self.frame_bench.setObjectName(u"frame_bench")
        self.frame_bench.setVisible(False)
        self.frame_bench.setFrameShape(QFrame.Shape.StyledPanel)
        self.horizontalLayout_bench = QHBoxLayout(self.frame_bench)
        self.horizontalLayout_bench.setSpacing(10)
        self.horizontalLayout_bench.setObjectName(u"horizontalLayout_bench")
        self.horizontalLayout_bench.setContentsMargins(10, 4, 6, 4)
        self.label_benchStripName = QLabel(self.frame_bench)
        self.label_benchStripName.setObjectName(u"label_benchStripName")

        self.horizontalLayout_bench.addWidget(self.label_benchStripName)

        self.line_benchPower = QFrame(self.frame_bench)
        self.line_benchPower.setObjectName(u"line_benchPower")
        self.line_benchPower.setFrameShape(QFrame.Shape.VLine)
        self.line_benchPower.setFrameShadow(QFrame.Shadow.Sunken)

        self.horizontalLayout_bench.addWidget(self.line_benchPower)

        self.label_benchPowerDot = QLabel(self.frame_bench)
        self.label_benchPowerDot.setObjectName(u"label_benchPowerDot")

        self.horizontalLayout_bench.addWidget(self.label_benchPowerDot)

        self.label_benchPower = QLabel(self.frame_bench)
        self.label_benchPower.setObjectName(u"label_benchPower")

        self.horizontalLayout_bench.addWidget(self.label_benchPower)

        self.line_benchJtag = QFrame(self.frame_bench)
        self.line_benchJtag.setObjectName(u"line_benchJtag")
        self.line_benchJtag.setFrameShape(QFrame.Shape.VLine)
        self.line_benchJtag.setFrameShadow(QFrame.Shadow.Sunken)

        self.horizontalLayout_bench.addWidget(self.line_benchJtag)

        self.label_benchJtagDot = QLabel(self.frame_bench)
        self.label_benchJtagDot.setObjectName(u"label_benchJtagDot")

        self.horizontalLayout_bench.addWidget(self.label_benchJtagDot)

        self.label_benchJtag = QLabel(self.frame_bench)
        self.label_benchJtag.setObjectName(u"label_benchJtag")

        self.horizontalLayout_bench.addWidget(self.label_benchJtag)

        self.horizontalSpacer_bench = QSpacerItem(20, 10, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_bench.addItem(self.horizontalSpacer_bench)

        self.pushButton_benchPowerCycle = QPushButton(self.frame_bench)
        self.pushButton_benchPowerCycle.setObjectName(u"pushButton_benchPowerCycle")

        self.horizontalLayout_bench.addWidget(self.pushButton_benchPowerCycle)

        self.toolButton_benchJtag = QToolButton(self.frame_bench)
        self.toolButton_benchJtag.setObjectName(u"toolButton_benchJtag")
        self.toolButton_benchJtag.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        self.horizontalLayout_bench.addWidget(self.toolButton_benchJtag)


        self.verticalLayout_main.addWidget(self.frame_bench)

        self.label_flashBlocked = QLabel(self.centralWidget_main)
        self.label_flashBlocked.setObjectName(u"label_flashBlocked")
        self.label_flashBlocked.setWordWrap(True)
        self.label_flashBlocked.setVisible(False)

        self.verticalLayout_main.addWidget(self.label_flashBlocked)

        self.tabWidget_main = QTabWidget(self.centralWidget_main)
        self.tabWidget_main.setObjectName(u"tabWidget_main")
        self.tab_flash = QWidget()
        self.tab_flash.setObjectName(u"tab_flash")
        self.verticalLayout_mapping = QVBoxLayout(self.tab_flash)
        self.verticalLayout_mapping.setObjectName(u"verticalLayout_mapping")
        self.horizontalLayout_programFilesHeader = QHBoxLayout()
        self.horizontalLayout_programFilesHeader.setObjectName(u"horizontalLayout_programFilesHeader")
        self.label_programFiles = QLabel(self.tab_flash)
        self.label_programFiles.setObjectName(u"label_programFiles")

        self.horizontalLayout_programFilesHeader.addWidget(self.label_programFiles)

        self.horizontalSpacer_programFiles = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_programFilesHeader.addItem(self.horizontalSpacer_programFiles)

        self.pushButton_addLocalProgram = QPushButton(self.tab_flash)
        self.pushButton_addLocalProgram.setObjectName(u"pushButton_addLocalProgram")

        self.horizontalLayout_programFilesHeader.addWidget(self.pushButton_addLocalProgram)

        self.pushButton_removeProgram = QPushButton(self.tab_flash)
        self.pushButton_removeProgram.setObjectName(u"pushButton_removeProgram")

        self.horizontalLayout_programFilesHeader.addWidget(self.pushButton_removeProgram)


        self.verticalLayout_mapping.addLayout(self.horizontalLayout_programFilesHeader)

        self.tableWidget_programFiles = QTableWidget(self.tab_flash)
        if (self.tableWidget_programFiles.columnCount() < 7):
            self.tableWidget_programFiles.setColumnCount(7)
        __qtablewidgetitem = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(0, __qtablewidgetitem)
        __qtablewidgetitem1 = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(1, __qtablewidgetitem1)
        __qtablewidgetitem2 = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(2, __qtablewidgetitem2)
        __qtablewidgetitem3 = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(3, __qtablewidgetitem3)
        __qtablewidgetitem4 = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(4, __qtablewidgetitem4)
        __qtablewidgetitem5 = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(5, __qtablewidgetitem5)
        __qtablewidgetitem6 = QTableWidgetItem()
        self.tableWidget_programFiles.setHorizontalHeaderItem(6, __qtablewidgetitem6)
        self.tableWidget_programFiles.setObjectName(u"tableWidget_programFiles")
        self.tableWidget_programFiles.setEditTriggers(QAbstractItemView.EditTrigger.SelectedClicked|QAbstractItemView.EditTrigger.EditKeyPressed|QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.tableWidget_programFiles.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tableWidget_programFiles.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tableWidget_programFiles.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableWidget_programFiles.horizontalHeader().setStretchLastSection(False)
        self.tableWidget_programFiles.verticalHeader().setVisible(False)

        self.verticalLayout_mapping.addWidget(self.tableWidget_programFiles)

        self.horizontalLayout_symbolFilesHeader = QHBoxLayout()
        self.horizontalLayout_symbolFilesHeader.setObjectName(u"horizontalLayout_symbolFilesHeader")
        self.label_symbolFiles = QLabel(self.tab_flash)
        self.label_symbolFiles.setObjectName(u"label_symbolFiles")

        self.horizontalLayout_symbolFilesHeader.addWidget(self.label_symbolFiles)

        self.horizontalSpacer_symbolFiles = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_symbolFilesHeader.addItem(self.horizontalSpacer_symbolFiles)

        self.pushButton_addLocalSymbol = QPushButton(self.tab_flash)
        self.pushButton_addLocalSymbol.setObjectName(u"pushButton_addLocalSymbol")

        self.horizontalLayout_symbolFilesHeader.addWidget(self.pushButton_addLocalSymbol)

        self.pushButton_removeSymbol = QPushButton(self.tab_flash)
        self.pushButton_removeSymbol.setObjectName(u"pushButton_removeSymbol")

        self.horizontalLayout_symbolFilesHeader.addWidget(self.pushButton_removeSymbol)


        self.verticalLayout_mapping.addLayout(self.horizontalLayout_symbolFilesHeader)

        self.tableWidget_symbolFiles = QTableWidget(self.tab_flash)
        if (self.tableWidget_symbolFiles.columnCount() < 5):
            self.tableWidget_symbolFiles.setColumnCount(5)
        __qtablewidgetitem7 = QTableWidgetItem()
        self.tableWidget_symbolFiles.setHorizontalHeaderItem(0, __qtablewidgetitem7)
        __qtablewidgetitem8 = QTableWidgetItem()
        self.tableWidget_symbolFiles.setHorizontalHeaderItem(1, __qtablewidgetitem8)
        __qtablewidgetitem9 = QTableWidgetItem()
        self.tableWidget_symbolFiles.setHorizontalHeaderItem(2, __qtablewidgetitem9)
        __qtablewidgetitem10 = QTableWidgetItem()
        self.tableWidget_symbolFiles.setHorizontalHeaderItem(3, __qtablewidgetitem10)
        __qtablewidgetitem11 = QTableWidgetItem()
        self.tableWidget_symbolFiles.setHorizontalHeaderItem(4, __qtablewidgetitem11)
        self.tableWidget_symbolFiles.setObjectName(u"tableWidget_symbolFiles")
        self.tableWidget_symbolFiles.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tableWidget_symbolFiles.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tableWidget_symbolFiles.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tableWidget_symbolFiles.horizontalHeader().setStretchLastSection(False)
        self.tableWidget_symbolFiles.verticalHeader().setVisible(False)

        self.verticalLayout_mapping.addWidget(self.tableWidget_symbolFiles)

        self.tabWidget_main.addTab(self.tab_flash, "")
        self.tab_setting = QWidget()
        self.tab_setting.setObjectName(u"tab_setting")
        self.verticalLayout_settingTab = QVBoxLayout(self.tab_setting)
        self.verticalLayout_settingTab.setObjectName(u"verticalLayout_settingTab")
        self.verticalLayout_settingTab.setContentsMargins(0, 0, 0, 0)
        self.scrollArea_setting = QScrollArea(self.tab_setting)
        self.scrollArea_setting.setObjectName(u"scrollArea_setting")
        self.scrollArea_setting.setFrameShape(QFrame.Shape.NoFrame)
        self.scrollArea_setting.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scrollArea_setting.setWidgetResizable(True)
        self.scrollAreaWidgetContents_setting = QWidget()
        self.scrollAreaWidgetContents_setting.setObjectName(u"scrollAreaWidgetContents_setting")
        self.verticalLayout_settingScroll = QVBoxLayout(self.scrollAreaWidgetContents_setting)
        self.verticalLayout_settingScroll.setSpacing(12)
        self.verticalLayout_settingScroll.setObjectName(u"verticalLayout_settingScroll")
        self.verticalLayout_settingScroll.setContentsMargins(14, 14, 14, 14)
        self.groupBox_profile = QGroupBox(self.scrollAreaWidgetContents_setting)
        self.groupBox_profile.setObjectName(u"groupBox_profile")
        self.gridLayout_profile = QGridLayout(self.groupBox_profile)
        self.gridLayout_profile.setObjectName(u"gridLayout_profile")
        self.gridLayout_profile.setHorizontalSpacing(8)
        self.gridLayout_profile.setVerticalSpacing(6)
        self.label_profile = QLabel(self.groupBox_profile)
        self.label_profile.setObjectName(u"label_profile")

        self.gridLayout_profile.addWidget(self.label_profile, 0, 0, 1, 1)

        self.comboBox_profile = QComboBox(self.groupBox_profile)
        self.comboBox_profile.setObjectName(u"comboBox_profile")
        sizePolicy.setHeightForWidth(self.comboBox_profile.sizePolicy().hasHeightForWidth())
        self.comboBox_profile.setSizePolicy(sizePolicy)

        self.gridLayout_profile.addWidget(self.comboBox_profile, 0, 1, 1, 1)

        self.pushButton_reloadProfiles = QPushButton(self.groupBox_profile)
        self.pushButton_reloadProfiles.setObjectName(u"pushButton_reloadProfiles")

        self.gridLayout_profile.addWidget(self.pushButton_reloadProfiles, 0, 2, 1, 1)

        self.label_downloadDir = QLabel(self.groupBox_profile)
        self.label_downloadDir.setObjectName(u"label_downloadDir")

        self.gridLayout_profile.addWidget(self.label_downloadDir, 1, 0, 1, 1)

        self.lineEdit_downloadDir = QLineEdit(self.groupBox_profile)
        self.lineEdit_downloadDir.setObjectName(u"lineEdit_downloadDir")

        self.gridLayout_profile.addWidget(self.lineEdit_downloadDir, 1, 1, 1, 1)

        self.pushButton_browseDownloadDir = QPushButton(self.groupBox_profile)
        self.pushButton_browseDownloadDir.setObjectName(u"pushButton_browseDownloadDir")

        self.gridLayout_profile.addWidget(self.pushButton_browseDownloadDir, 1, 2, 1, 1)

        self.label_settingError = QLabel(self.groupBox_profile)
        self.label_settingError.setObjectName(u"label_settingError")
        self.label_settingError.setWordWrap(True)

        self.gridLayout_profile.addWidget(self.label_settingError, 2, 1, 1, 2)

        self.gridLayout_profile.setColumnStretch(1, 1)

        self.verticalLayout_settingScroll.addWidget(self.groupBox_profile)

        self.groupBox_gitlab = QGroupBox(self.scrollAreaWidgetContents_setting)
        self.groupBox_gitlab.setObjectName(u"groupBox_gitlab")
        self.gridLayout_gitlab = QGridLayout(self.groupBox_gitlab)
        self.gridLayout_gitlab.setObjectName(u"gridLayout_gitlab")
        self.gridLayout_gitlab.setHorizontalSpacing(8)
        self.gridLayout_gitlab.setVerticalSpacing(6)
        self.label_gitlabUrl = QLabel(self.groupBox_gitlab)
        self.label_gitlabUrl.setObjectName(u"label_gitlabUrl")

        self.gridLayout_gitlab.addWidget(self.label_gitlabUrl, 0, 0, 1, 1)

        self.lineEdit_gitlabUrl = QLineEdit(self.groupBox_gitlab)
        self.lineEdit_gitlabUrl.setObjectName(u"lineEdit_gitlabUrl")

        self.gridLayout_gitlab.addWidget(self.lineEdit_gitlabUrl, 0, 1, 1, 2)

        self.label_token = QLabel(self.groupBox_gitlab)
        self.label_token.setObjectName(u"label_token")

        self.gridLayout_gitlab.addWidget(self.label_token, 1, 0, 1, 1)

        self.lineEdit_token = QLineEdit(self.groupBox_gitlab)
        self.lineEdit_token.setObjectName(u"lineEdit_token")
        self.lineEdit_token.setEchoMode(QLineEdit.EchoMode.Password)

        self.gridLayout_gitlab.addWidget(self.lineEdit_token, 1, 1, 1, 2)

        self.gridLayout_gitlab.setColumnStretch(1, 1)

        self.verticalLayout_settingScroll.addWidget(self.groupBox_gitlab)

        self.groupBox_winidea = QGroupBox(self.scrollAreaWidgetContents_setting)
        self.groupBox_winidea.setObjectName(u"groupBox_winidea")
        self.gridLayout_winidea = QGridLayout(self.groupBox_winidea)
        self.gridLayout_winidea.setObjectName(u"gridLayout_winidea")
        self.gridLayout_winidea.setHorizontalSpacing(8)
        self.gridLayout_winidea.setVerticalSpacing(6)
        self.label_instance = QLabel(self.groupBox_winidea)
        self.label_instance.setObjectName(u"label_instance")

        self.gridLayout_winidea.addWidget(self.label_instance, 0, 0, 1, 1)

        self.comboBox_instance = QComboBox(self.groupBox_winidea)
        self.comboBox_instance.setObjectName(u"comboBox_instance")
        sizePolicy.setHeightForWidth(self.comboBox_instance.sizePolicy().hasHeightForWidth())
        self.comboBox_instance.setSizePolicy(sizePolicy)

        self.gridLayout_winidea.addWidget(self.comboBox_instance, 0, 1, 1, 1)

        self.pushButton_refreshInstances = QPushButton(self.groupBox_winidea)
        self.pushButton_refreshInstances.setObjectName(u"pushButton_refreshInstances")

        self.gridLayout_winidea.addWidget(self.pushButton_refreshInstances, 0, 2, 1, 1)

        self.label_afterFlash = QLabel(self.groupBox_winidea)
        self.label_afterFlash.setObjectName(u"label_afterFlash")

        self.gridLayout_winidea.addWidget(self.label_afterFlash, 1, 0, 1, 1)

        self.widget_afterFlash = QWidget(self.groupBox_winidea)
        self.widget_afterFlash.setObjectName(u"widget_afterFlash")
        self.horizontalLayout_afterFlash = QHBoxLayout(self.widget_afterFlash)
        self.horizontalLayout_afterFlash.setSpacing(18)
        self.horizontalLayout_afterFlash.setObjectName(u"horizontalLayout_afterFlash")
        self.horizontalLayout_afterFlash.setContentsMargins(0, 0, 0, 0)
        self.checkBox_reset = QCheckBox(self.widget_afterFlash)
        self.checkBox_reset.setObjectName(u"checkBox_reset")
        self.checkBox_reset.setChecked(True)

        self.horizontalLayout_afterFlash.addWidget(self.checkBox_reset)

        self.checkBox_run = QCheckBox(self.widget_afterFlash)
        self.checkBox_run.setObjectName(u"checkBox_run")

        self.horizontalLayout_afterFlash.addWidget(self.checkBox_run)

        self.checkBox_verifyFlash = QCheckBox(self.widget_afterFlash)
        self.checkBox_verifyFlash.setObjectName(u"checkBox_verifyFlash")

        self.horizontalLayout_afterFlash.addWidget(self.checkBox_verifyFlash)

        self.horizontalSpacer_afterFlash = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_afterFlash.addItem(self.horizontalSpacer_afterFlash)


        self.gridLayout_winidea.addWidget(self.widget_afterFlash, 1, 1, 1, 2)

        self.gridLayout_winidea.setColumnStretch(1, 1)

        self.verticalLayout_settingScroll.addWidget(self.groupBox_winidea)

        self.groupBox_bench = QGroupBox(self.scrollAreaWidgetContents_setting)
        self.groupBox_bench.setObjectName(u"groupBox_bench")
        self.gridLayout_bench = QGridLayout(self.groupBox_bench)
        self.gridLayout_bench.setObjectName(u"gridLayout_bench")
        self.gridLayout_bench.setHorizontalSpacing(10)
        self.gridLayout_bench.setVerticalSpacing(8)
        self.checkBox_benchEnabled = QCheckBox(self.groupBox_bench)
        self.checkBox_benchEnabled.setObjectName(u"checkBox_benchEnabled")

        self.gridLayout_bench.addWidget(self.checkBox_benchEnabled, 0, 0, 1, 4)

        self.label_benchName = QLabel(self.groupBox_bench)
        self.label_benchName.setObjectName(u"label_benchName")

        self.gridLayout_bench.addWidget(self.label_benchName, 1, 0, 1, 1)

        self.comboBox_benchName = QComboBox(self.groupBox_bench)
        self.comboBox_benchName.addItem("")
        self.comboBox_benchName.addItem("")
        self.comboBox_benchName.addItem("")
        self.comboBox_benchName.addItem("")
        self.comboBox_benchName.addItem("")
        self.comboBox_benchName.setObjectName(u"comboBox_benchName")
        self.comboBox_benchName.setMinimumSize(QSize(160, 0))

        self.gridLayout_bench.addWidget(self.comboBox_benchName, 1, 1, 1, 1)

        self.label_benchEcu = QLabel(self.groupBox_bench)
        self.label_benchEcu.setObjectName(u"label_benchEcu")
        self.label_benchEcu.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)

        self.gridLayout_bench.addWidget(self.label_benchEcu, 1, 2, 1, 1)

        self.comboBox_benchEcu = QComboBox(self.groupBox_bench)
        self.comboBox_benchEcu.addItem("")
        self.comboBox_benchEcu.addItem("")
        self.comboBox_benchEcu.setObjectName(u"comboBox_benchEcu")
        self.comboBox_benchEcu.setMinimumSize(QSize(160, 0))

        self.gridLayout_bench.addWidget(self.comboBox_benchEcu, 1, 3, 1, 1)

        self.label_benchWiringTitle = QLabel(self.groupBox_bench)
        self.label_benchWiringTitle.setObjectName(u"label_benchWiringTitle")

        self.gridLayout_bench.addWidget(self.label_benchWiringTitle, 2, 0, 1, 1)

        self.label_benchWiring = QLabel(self.groupBox_bench)
        self.label_benchWiring.setObjectName(u"label_benchWiring")
        self.label_benchWiring.setWordWrap(True)

        self.gridLayout_bench.addWidget(self.label_benchWiring, 2, 1, 1, 4)

        self.gridLayout_bench.setColumnStretch(4, 1)

        self.verticalLayout_settingScroll.addWidget(self.groupBox_bench)

        self.verticalSpacer_settingTab = QSpacerItem(20, 40, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout_settingScroll.addItem(self.verticalSpacer_settingTab)

        self.scrollArea_setting.setWidget(self.scrollAreaWidgetContents_setting)

        self.verticalLayout_settingTab.addWidget(self.scrollArea_setting)

        self.tabWidget_main.addTab(self.tab_setting, "")

        self.verticalLayout_main.addWidget(self.tabWidget_main)

        self.tabWidget_output = QTabWidget(self.centralWidget_main)
        self.tabWidget_output.setObjectName(u"tabWidget_output")
        self.tab_information = QWidget()
        self.tab_information.setObjectName(u"tab_information")
        self.verticalLayout_information = QVBoxLayout(self.tab_information)
        self.verticalLayout_information.setObjectName(u"verticalLayout_information")
        self.horizontalLayout_logBar = QHBoxLayout()
        self.horizontalLayout_logBar.setObjectName(u"horizontalLayout_logBar")
        self.horizontalSpacer_logBar = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_logBar.addItem(self.horizontalSpacer_logBar)

        self.pushButton_copyLog = QPushButton(self.tab_information)
        self.pushButton_copyLog.setObjectName(u"pushButton_copyLog")

        self.horizontalLayout_logBar.addWidget(self.pushButton_copyLog)

        self.pushButton_clearLog = QPushButton(self.tab_information)
        self.pushButton_clearLog.setObjectName(u"pushButton_clearLog")

        self.horizontalLayout_logBar.addWidget(self.pushButton_clearLog)

        self.pushButton_exportBundle = QPushButton(self.tab_information)
        self.pushButton_exportBundle.setObjectName(u"pushButton_exportBundle")

        self.horizontalLayout_logBar.addWidget(self.pushButton_exportBundle)


        self.verticalLayout_information.addLayout(self.horizontalLayout_logBar)

        self.plainTextEdit_log = QPlainTextEdit(self.tab_information)
        self.plainTextEdit_log.setObjectName(u"plainTextEdit_log")
        self.plainTextEdit_log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.plainTextEdit_log.setReadOnly(True)
        self.plainTextEdit_log.setMaximumBlockCount(20000)

        self.verticalLayout_information.addWidget(self.plainTextEdit_log)

        self.tabWidget_output.addTab(self.tab_information, "")

        self.verticalLayout_main.addWidget(self.tabWidget_output)

        self.verticalLayout_main.setStretch(3, 5)
        self.verticalLayout_main.setStretch(4, 2)
        MainWindow.setCentralWidget(self.centralWidget_main)
        self.menuBar_main = QMenuBar(MainWindow)
        self.menuBar_main.setObjectName(u"menuBar_main")
        self.menu_file = QMenu(self.menuBar_main)
        self.menu_file.setObjectName(u"menu_file")
        self.menu_view = QMenu(self.menuBar_main)
        self.menu_view.setObjectName(u"menu_view")
        self.menu_tools = QMenu(self.menuBar_main)
        self.menu_tools.setObjectName(u"menu_tools")
        self.menu_help = QMenu(self.menuBar_main)
        self.menu_help.setObjectName(u"menu_help")
        MainWindow.setMenuBar(self.menuBar_main)
        self.statusBar_main = QStatusBar(MainWindow)
        self.statusBar_main.setObjectName(u"statusBar_main")
        MainWindow.setStatusBar(self.statusBar_main)

        self.menuBar_main.addAction(self.menu_file.menuAction())
        self.menuBar_main.addAction(self.menu_view.menuAction())
        self.menuBar_main.addAction(self.menu_tools.menuAction())
        self.menuBar_main.addAction(self.menu_help.menuAction())
        self.menu_file.addAction(self.action_exportBundle)
        self.menu_file.addAction(self.action_openHistory)
        self.menu_file.addAction(self.action_openLogFolder)
        self.menu_file.addAction(self.action_openDownloadFolder)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.action_exit)
        self.menu_view.addAction(self.action_darkMode)
        self.menu_view.addSeparator()
        self.menu_view.addAction(self.action_tabFlash)
        self.menu_view.addAction(self.action_tabSetting)
        self.menu_tools.addAction(self.action_testGitlab)
        self.menu_tools.addAction(self.action_checkCores)
        self.menu_tools.addAction(self.action_restoreFiles)
        self.menu_tools.addSeparator()
        self.menu_tools.addAction(self.action_powerCycle)
        self.menu_tools.addAction(self.action_jtagConnect)
        self.menu_tools.addAction(self.action_jtagDisconnect)
        self.menu_tools.addSeparator()
        self.menu_tools.addAction(self.action_refreshInstances)
        self.menu_help.addAction(self.action_userGuide)
        self.menu_help.addAction(self.action_about)

        self.retranslateUi(MainWindow)

        self.tabWidget_main.setCurrentIndex(0)
        self.tabWidget_output.setCurrentIndex(0)


        QMetaObject.connectSlotsByName(MainWindow)
    # setupUi

    def retranslateUi(self, MainWindow):
        MainWindow.setWindowTitle(QCoreApplication.translate("MainWindow", u"WFlash", None))
        self.action_exportBundle.setText(QCoreApplication.translate("MainWindow", u"Export debug bundle\u2026", None))
#if QT_CONFIG(shortcut)
        self.action_exportBundle.setShortcut(QCoreApplication.translate("MainWindow", u"Ctrl+E", None))
#endif // QT_CONFIG(shortcut)
        self.action_openHistory.setText(QCoreApplication.translate("MainWindow", u"Open flash history", None))
        self.action_openLogFolder.setText(QCoreApplication.translate("MainWindow", u"Open log folder", None))
        self.action_openDownloadFolder.setText(QCoreApplication.translate("MainWindow", u"Open download folder", None))
        self.action_exit.setText(QCoreApplication.translate("MainWindow", u"Exit", None))
#if QT_CONFIG(shortcut)
        self.action_exit.setShortcut(QCoreApplication.translate("MainWindow", u"Ctrl+Q", None))
#endif // QT_CONFIG(shortcut)
        self.action_darkMode.setText(QCoreApplication.translate("MainWindow", u"Dark mode", None))
        self.action_tabFlash.setText(QCoreApplication.translate("MainWindow", u"Flash", None))
#if QT_CONFIG(shortcut)
        self.action_tabFlash.setShortcut(QCoreApplication.translate("MainWindow", u"Ctrl+1", None))
#endif // QT_CONFIG(shortcut)
        self.action_tabSetting.setText(QCoreApplication.translate("MainWindow", u"Setting", None))
#if QT_CONFIG(shortcut)
        self.action_tabSetting.setShortcut(QCoreApplication.translate("MainWindow", u"Ctrl+2", None))
#endif // QT_CONFIG(shortcut)
        self.action_testGitlab.setText(QCoreApplication.translate("MainWindow", u"Test GitLab connection", None))
        self.action_checkCores.setText(QCoreApplication.translate("MainWindow", u"Check winIDEA cores", None))
        self.action_restoreFiles.setText(QCoreApplication.translate("MainWindow", u"Restore winIDEA files\u2026", None))
        self.action_powerCycle.setText(QCoreApplication.translate("MainWindow", u"Power-cycle ECU", None))
#if QT_CONFIG(tooltip)
        self.action_powerCycle.setToolTip(QCoreApplication.translate("MainWindow", u"Switch the ECU's power off and on through Switch Debugger (Setting tab). JTAG stays connected.", None))
#endif // QT_CONFIG(tooltip)
        self.action_jtagConnect.setText(QCoreApplication.translate("MainWindow", u"Connect JTAG", None))
        self.action_jtagDisconnect.setText(QCoreApplication.translate("MainWindow", u"Disconnect JTAG", None))
#if QT_CONFIG(tooltip)
        self.action_jtagDisconnect.setToolTip(QCoreApplication.translate("MainWindow", u"Releases the JTAG port. Switch Debugger connects one port at a time, so this disconnects whichever port is connected.", None))
#endif // QT_CONFIG(tooltip)
        self.action_refreshInstances.setText(QCoreApplication.translate("MainWindow", u"Refresh winIDEA instances", None))
#if QT_CONFIG(shortcut)
        self.action_refreshInstances.setShortcut(QCoreApplication.translate("MainWindow", u"F5", None))
#endif // QT_CONFIG(shortcut)
        self.action_userGuide.setText(QCoreApplication.translate("MainWindow", u"User Guide", None))
#if QT_CONFIG(shortcut)
        self.action_userGuide.setShortcut(QCoreApplication.translate("MainWindow", u"F1", None))
#endif // QT_CONFIG(shortcut)
        self.action_about.setText(QCoreApplication.translate("MainWindow", u"About WFlash", None))
        self.pushButton_flash.setText(QCoreApplication.translate("MainWindow", u"Flash", None))
        self.pushButton_flash.setProperty(u"state", QCoreApplication.translate("MainWindow", u"idle", None))
        self.pushButton_loadWinidea.setText(QCoreApplication.translate("MainWindow", u"Load to\n"
"winIDEA", None))
#if QT_CONFIG(tooltip)
        self.pushButton_loadWinidea.setToolTip(QCoreApplication.translate("MainWindow", u"Write the file lists into winIDEA without programming.", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(accessibility)
        self.pushButton_loadWinidea.setAccessibleName(QCoreApplication.translate("MainWindow", u"Load to winIDEA", None))
#endif // QT_CONFIG(accessibility)
        self.label_flashStats.setText(QCoreApplication.translate("MainWindow", u"ETA: -- | Speed: --", None))
        self.label_step.setText(QCoreApplication.translate("MainWindow", u"Step: Idle", None))
        self.label_benchStripName.setText(QCoreApplication.translate("MainWindow", u"Bench 2 \u00b7 ECU 1", None))
        self.label_benchPowerDot.setText(QCoreApplication.translate("MainWindow", u"\u25cf", None))
        self.label_benchPower.setText(QCoreApplication.translate("MainWindow", u"Power unknown", None))
        self.label_benchJtagDot.setText(QCoreApplication.translate("MainWindow", u"\u25cf", None))
        self.label_benchJtag.setText(QCoreApplication.translate("MainWindow", u"JTAG unknown", None))
        self.pushButton_benchPowerCycle.setText(QCoreApplication.translate("MainWindow", u"Power-cycle ECU", None))
        self.toolButton_benchJtag.setText(QCoreApplication.translate("MainWindow", u"JTAG", None))
        self.label_programFiles.setText(QCoreApplication.translate("MainWindow", u"Program Files", None))
        self.pushButton_addLocalProgram.setText(QCoreApplication.translate("MainWindow", u"+ Add local file\u2026", None))
        self.pushButton_removeProgram.setText(QCoreApplication.translate("MainWindow", u"Remove", None))
        ___qtablewidgetitem = self.tableWidget_programFiles.horizontalHeaderItem(1)
        ___qtablewidgetitem.setText(QCoreApplication.translate("MainWindow", u"Part", None))
        ___qtablewidgetitem1 = self.tableWidget_programFiles.horizontalHeaderItem(2)
        ___qtablewidgetitem1.setText(QCoreApplication.translate("MainWindow", u"Source", None))
        ___qtablewidgetitem2 = self.tableWidget_programFiles.horizontalHeaderItem(3)
        ___qtablewidgetitem2.setText(QCoreApplication.translate("MainWindow", u"File", None))
        ___qtablewidgetitem3 = self.tableWidget_programFiles.horizontalHeaderItem(4)
        ___qtablewidgetitem3.setText(QCoreApplication.translate("MainWindow", u"Build", None))
        ___qtablewidgetitem4 = self.tableWidget_programFiles.horizontalHeaderItem(5)
        ___qtablewidgetitem4.setText(QCoreApplication.translate("MainWindow", u"Offset", None))
        self.label_symbolFiles.setText(QCoreApplication.translate("MainWindow", u"Symbol Files (App_M7)", None))
        self.pushButton_addLocalSymbol.setText(QCoreApplication.translate("MainWindow", u"+ Add local file\u2026", None))
        self.pushButton_removeSymbol.setText(QCoreApplication.translate("MainWindow", u"Remove", None))
        ___qtablewidgetitem5 = self.tableWidget_symbolFiles.horizontalHeaderItem(1)
        ___qtablewidgetitem5.setText(QCoreApplication.translate("MainWindow", u"Part", None))
        ___qtablewidgetitem6 = self.tableWidget_symbolFiles.horizontalHeaderItem(2)
        ___qtablewidgetitem6.setText(QCoreApplication.translate("MainWindow", u"Follows", None))
        ___qtablewidgetitem7 = self.tableWidget_symbolFiles.horizontalHeaderItem(3)
        ___qtablewidgetitem7.setText(QCoreApplication.translate("MainWindow", u"File", None))
        ___qtablewidgetitem8 = self.tableWidget_symbolFiles.horizontalHeaderItem(4)
        ___qtablewidgetitem8.setText(QCoreApplication.translate("MainWindow", u"Build", None))
        self.tabWidget_main.setTabText(self.tabWidget_main.indexOf(self.tab_flash), QCoreApplication.translate("MainWindow", u"Flash", None))
        self.groupBox_profile.setTitle(QCoreApplication.translate("MainWindow", u"General", None))
        self.label_profile.setText(QCoreApplication.translate("MainWindow", u"Profile", None))
        self.pushButton_reloadProfiles.setText(QCoreApplication.translate("MainWindow", u"Reload", None))
        self.label_downloadDir.setText(QCoreApplication.translate("MainWindow", u"Download folder", None))
        self.pushButton_browseDownloadDir.setText(QCoreApplication.translate("MainWindow", u"Browse\u2026", None))
        self.label_settingError.setText("")
        self.groupBox_gitlab.setTitle(QCoreApplication.translate("MainWindow", u"GitLab connection", None))
        self.label_gitlabUrl.setText(QCoreApplication.translate("MainWindow", u"GitLab URL", None))
        self.lineEdit_gitlabUrl.setPlaceholderText(QCoreApplication.translate("MainWindow", u"https://gitlab.example.com/group", None))
        self.label_token.setText(QCoreApplication.translate("MainWindow", u"Access token", None))
        self.lineEdit_token.setPlaceholderText(QCoreApplication.translate("MainWindow", u"Personal Access Token (scope read_api)", None))
        self.groupBox_winidea.setTitle(QCoreApplication.translate("MainWindow", u"winIDEA", None))
        self.label_instance.setText(QCoreApplication.translate("MainWindow", u"Instance", None))
        self.pushButton_refreshInstances.setText(QCoreApplication.translate("MainWindow", u"Refresh", None))
        self.label_afterFlash.setText(QCoreApplication.translate("MainWindow", u"After flash", None))
        self.checkBox_reset.setText(QCoreApplication.translate("MainWindow", u"Reset target", None))
        self.checkBox_run.setText(QCoreApplication.translate("MainWindow", u"Run after reset", None))
        self.checkBox_verifyFlash.setText(QCoreApplication.translate("MainWindow", u"Verify samples", None))
#if QT_CONFIG(tooltip)
        self.checkBox_verifyFlash.setToolTip(QCoreApplication.translate("MainWindow", u"Read samples of the flash back and compare them with the files. Adds about 3 minutes.", None))
#endif // QT_CONFIG(tooltip)
        self.groupBox_bench.setTitle(QCoreApplication.translate("MainWindow", u"Bench power and JTAG", None))
#if QT_CONFIG(tooltip)
        self.checkBox_benchEnabled.setToolTip(QCoreApplication.translate("MainWindow", u"WFlash switches only this ECU's JTAG port and power relay, and never while a flash runs. A power cycle keeps the power off 1 s and waits 1 s after power on. With this on, Flash power-cycles the ECU instead of resetting it. The controls are on the Flash tab and in Tools.", None))
#endif // QT_CONFIG(tooltip)
        self.checkBox_benchEnabled.setText(QCoreApplication.translate("MainWindow", u"Control JTAG and ECU power from WFlash", None))
        self.label_benchName.setText(QCoreApplication.translate("MainWindow", u"Bench", None))
        self.comboBox_benchName.setItemText(0, QCoreApplication.translate("MainWindow", u"Bench 1", None))
        self.comboBox_benchName.setItemText(1, QCoreApplication.translate("MainWindow", u"Bench 2", None))
        self.comboBox_benchName.setItemText(2, QCoreApplication.translate("MainWindow", u"Bench 3", None))
        self.comboBox_benchName.setItemText(3, QCoreApplication.translate("MainWindow", u"Bench 4", None))
        self.comboBox_benchName.setItemText(4, QCoreApplication.translate("MainWindow", u"Bench 5", None))

        self.label_benchEcu.setText(QCoreApplication.translate("MainWindow", u"ECU", None))
        self.comboBox_benchEcu.setItemText(0, QCoreApplication.translate("MainWindow", u"ECU 0", None))
        self.comboBox_benchEcu.setItemText(1, QCoreApplication.translate("MainWindow", u"ECU 1", None))

        self.label_benchWiringTitle.setText(QCoreApplication.translate("MainWindow", u"Wiring", None))
        self.tabWidget_main.setTabText(self.tabWidget_main.indexOf(self.tab_setting), QCoreApplication.translate("MainWindow", u"Setting", None))
        self.pushButton_copyLog.setText(QCoreApplication.translate("MainWindow", u"Copy", None))
        self.pushButton_clearLog.setText(QCoreApplication.translate("MainWindow", u"Clear", None))
        self.pushButton_exportBundle.setText(QCoreApplication.translate("MainWindow", u"Export debug bundle\u2026", None))
        self.tabWidget_output.setTabText(self.tabWidget_output.indexOf(self.tab_information), QCoreApplication.translate("MainWindow", u"Information", None))
        self.menu_file.setTitle(QCoreApplication.translate("MainWindow", u"&File", None))
        self.menu_view.setTitle(QCoreApplication.translate("MainWindow", u"&View", None))
        self.menu_tools.setTitle(QCoreApplication.translate("MainWindow", u"&Tools", None))
        self.menu_help.setTitle(QCoreApplication.translate("MainWindow", u"&Help", None))
    # retranslateUi

