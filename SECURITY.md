# Security

## Report a problem

Please don't open a public issue. On this repository's page, open the **Security** tab and choose **Report a vulnerability**. Only you and the maintainer can read it.

Helpful to know: what someone could do with it, the steps, your system (Windows, WSL or both) and the version (`wellkept --version`). **Never send real chats, keys or your `~/.claude.json`.** Made-up data is enough.

wellkept is made by one person. I read every report and tell you what I'll do about it. When it's fixed, I name you in the release notes if you like.

Fixes go into the newest version only.

## What wellkept promises

If you can break one of these, it is a security problem:

- The dashboard listens on 127.0.0.1 only. Nobody else on your network can open it.
- Every start makes a new key. Without it, the dashboard gives out no data. Other websites can't make it change anything.
- It never opens `.credentials.json`. From `~/.claude.json`, which holds account data too, it keeps only the MCP servers and the list of project folders.
- It sends nothing about you anywhere: no account, no telemetry.
- Known kinds of keys and passwords are hidden where it shows text. The box where you edit a file shows the real text.
- Before it changes something of Claude Code's, it shows you the change and keeps a copy.

## What it can't protect you from

A program that already runs under your user name can read `~/.claude` without wellkept.
