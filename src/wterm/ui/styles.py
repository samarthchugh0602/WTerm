"""Dark theme with green accents. Colours come from config via get_css_variables()."""

CSS = """
Screen {
    background: $wt-bg;
    color: $wt-text;
}

/* ------------------------------------------------------------ layout */
#main { height: 1fr; }

#sidebar {
    background: $wt-panel;
    border-right: solid $wt-in;
}
#logo {
    height: 3;
    padding: 0 2;
    content-align: left middle;
    background: $wt-panel;
}
#search {
    margin: 0 1;
    height: 3;
    border: round $wt-in;
    background: $wt-bg;
    color: $wt-text;
}
#search:focus { border: round $wt-accent; }
#search > .input--placeholder { color: $wt-muted; }

ChatList {
    height: 1fr;
    background: $wt-panel;
    border: none;
    padding: 0;
    scrollbar-size-vertical: 1;
    scrollbar-color: $wt-in;
    scrollbar-background: $wt-panel;
}
ChatList:focus { border: none; }
ChatList > .option-list--option { padding: 0 1; }
ChatList > .option-list--option-hover { background: $wt-in 50%; }
ChatList > .option-list--option-highlighted { background: $wt-in; color: $wt-text; text-style: none; }
ChatList:focus > .option-list--option-highlighted { background: $wt-out; color: $wt-text; text-style: none; }
ChatList > .option-list--option-disabled { color: $wt-muted; }
ChatList > .option-list--separator { color: $wt-panel; }

#chats-empty {
    height: 1fr;
    padding: 2 2;
    color: $wt-muted;
    content-align: center middle;
    text-align: center;
}

#conversation { width: 1fr; background: $wt-bg; }
#chat-header {
    height: 3;
    background: $wt-panel;
    padding: 0 2;
    border-bottom: solid $wt-in;
}
#chat-title { width: 1fr; text-style: bold; content-align: left middle; }
#chat-sub { width: auto; color: $wt-muted; content-align: right middle; }

MessageList {
    height: 1fr;
    padding: 0 1;
    background: $wt-bg;
    scrollbar-size-vertical: 1;
    scrollbar-color: $wt-in;
    scrollbar-background: $wt-bg;
}
MessageList:focus { border: none; }
MessageList > .placeholder {
    width: 100%;
    height: 100%;
    content-align: center middle;
    text-align: center;
    color: $wt-muted;
}

DayDivider { width: 100%; height: 1; margin: 1 0 1 0; content-align: center middle; color: $wt-muted; }
MessageRow { width: 100%; height: auto; layout: horizontal; margin: 0 0 1 0; }
MessageRow.in { align-horizontal: left; }
MessageRow.out { align-horizontal: right; }
Bubble { width: auto; max-width: 78%; height: auto; padding: 0 1; }
MessageRow.in Bubble { background: $wt-in; }
MessageRow.out Bubble { background: $wt-out; }
MessageRow.selected Bubble { outline: round $wt-accent; }

#reply-banner {
    display: none;
    height: auto;
    padding: 0 2;
    background: $wt-panel;
    color: $wt-muted;
    border-top: solid $wt-accent;
}
#reply-banner.active { display: block; }
#composer-box { height: auto; background: $wt-panel; padding: 0 1; }
#composer { border: round $wt-in; background: $wt-bg; color: $wt-text; }
#composer:focus { border: round $wt-accent; }
#composer > .input--placeholder { color: $wt-muted; }

StatusBar {
    dock: bottom;
    height: 1;
    background: $wt-panel;
    color: $wt-muted;
    padding: 0 1;
}

/* ------------------------------------------------------------ narrow terminals: one pane at a time */
ChatScreen.narrow #sidebar { border-right: none; }
ChatScreen.narrow.chat-open #sidebar { display: none; }
ChatScreen.narrow.no-chat #conversation { display: none; }

/* ------------------------------------------------------------ dialogs */
ConfirmScreen, NewChatScreen, SettingsScreen { align: center middle; background: $wt-bg 70%; }
#dialog {
    width: 60;
    max-width: 95%;
    height: auto;
    max-height: 90%;
    padding: 1 2;
    background: $wt-panel;
    border: round $wt-accent;
}
#dialog-title { text-style: bold; color: $wt-accent; margin-bottom: 1; }
#dialog-buttons { height: auto; margin-top: 1; align-horizontal: right; }
#dialog-buttons Button { margin-left: 2; }
#new-results { height: auto; max-height: 12; margin-top: 1; background: $wt-panel; border: none; }
#new-hint { color: $wt-muted; margin-top: 1; }
.setting-row { height: 3; }
.setting-row Label { width: 1fr; content-align: left middle; height: 3; }
.warn { color: $wt-muted; margin-top: 1; }

/* ------------------------------------------------------------ login */
LoginScreen { align: center middle; background: $wt-bg; }
#login-box { width: auto; max-width: 100%; height: auto; padding: 1 3; border: round $wt-accent; background: $wt-panel; }
#login-title { text-style: bold; color: $wt-accent; }
#login-qr { width: auto; height: auto; margin: 1 0; padding: 0; background: black; color: white; }
#login-steps { margin-bottom: 1; }
#login-note { color: $wt-muted; }

Button { min-width: 12; }
Button.-primary { background: $wt-accent; color: black; }
"""
