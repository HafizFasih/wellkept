# wellkept

**Your Claude Code setup, well kept.** See what Claude Code keeps on your computer, and fix it with Undo.

![The Overview: a missing script and 5 chats about to be deleted, what each new chat starts with, and which projects used the most.](https://github.com/HafizFasih/wellkept/raw/main/docs/images/overview.png)

Aisha uses Claude Code every day. One morning she looks for a chat from last month, the one where they solved the payment bug. It's gone: Claude Code deletes a chat 30 days after its last use, unless you change that. She starts wellkept, and a page opens in her browser. It shows which chats go next, and she keeps the important ones. It also shows that two connected services she never used add thousands of tokens to every new chat. She turns them off, with one click to undo it.

![The Retention page: 5 chats will be deleted within 7 days, among them the one about the payment bug, in 3 days.](https://github.com/HafizFasih/wellkept/raw/main/docs/images/retention.png)

It's free, and it runs only on your computer. No account, no telemetry, no AI inside.

## What you can do with it

- **Keep your chats.** See when each one will be deleted, keep a copy forever, restore it later.
- **Find anything.** Search every chat you ever had, and open it at that message.
- **Go back.** Fork a chat at any turn that went well, and go on from there.
- **Start chats lighter.** See what your tools and instructions add to every new chat, and turn off what you don't use.
- **Catch slips.** A guard stops a command before Claude runs it, for example one that prints your passwords.
- **See where your usage went,** by project, chat and turn, with the reason in plain words.
- **Look after Claude's memory.** Read, search, correct and delete what it noted about you and your projects.
- **Windows and WSL together.** Both sides in one place, with what differs between them.

Before wellkept changes a file of Claude Code's, you see exactly what will change. It keeps a backup, and there is Undo.

![The window before a change: turning off the calendar service, with the exact lines that go into settings.json.](https://github.com/HafizFasih/wellkept/raw/main/docs/images/confirm.png)

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), a free program that installs Python tools. Then, on Windows or in WSL:

```sh
uv tool install wellkept
```

New to this? [Install, step by step](https://github.com/HafizFasih/wellkept/blob/main/docs/guide/install.mdx).

## Start

```sh
wellkept start
```

The dashboard opens in your browser. The Guide is inside it, the open book in the menu on the left. New here? [Take a look around](https://github.com/HafizFasih/wellkept/blob/main/docs/guide/start.mdx) in 5 minutes. That tour changes nothing.

`wellkept stop` stops it, and `wellkept uninstall` removes it. It asks about everything first.

## Good to know

- **Privacy:** it listens only on your own computer, needs a new key at every start, and never opens the file with your login. [Privacy](https://github.com/HafizFasih/wellkept/blob/main/docs/guide/privacy.mdx) says where that protection ends.
- **What it touches:** the [short list](https://github.com/HafizFasih/wellkept/blob/main/docs/guide/reference/what-it-writes.mdx), or [every detail](https://github.com/HafizFasih/wellkept/blob/main/docs/details/what-it-touches.md).
- **Systems:** used daily on Windows 11 and WSL (Ubuntu). macOS is untested. If you try it there, please tell how it went.
- **Claude Code changes often.** Its files aren't documented, so an update can break something here. wellkept warns before it deletes, moves or restores with a version it wasn't tested with.
- **It can't show how much of your plan is left.** Claude Code doesn't save that.

## Help and licence

Something wrong, or an idea? Open an issue. Want to change the code? Start with [CONTRIBUTING.md](https://github.com/HafizFasih/wellkept/blob/main/CONTRIBUTING.md). Security problems: [SECURITY.md](https://github.com/HafizFasih/wellkept/blob/main/SECURITY.md).

wellkept is free and open source under the [AGPL-3.0](https://github.com/HafizFasih/wellkept/blob/main/LICENSE). If you pass on a changed version, or let others use it over a network, you must offer them its source under the same licence. The name and the logo aren't part of that: [TRADEMARK.md](https://github.com/HafizFasih/wellkept/blob/main/TRADEMARK.md).

The fonts and libraries in the dashboard have their own licences, listed at `/licenses.txt` in it.

wellkept is an independent project, not made or approved by Anthropic.
