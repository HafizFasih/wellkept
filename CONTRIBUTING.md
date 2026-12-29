# Helping with wellkept

Thank you for looking in here. The most useful things, in this order:

1. **Say what went wrong.** Open an issue. Where you got stuck counts too, even if nothing was broken.
2. **Try it where I can't.** Above all on macOS, which is untested.
3. **Fix something small**, such as a typo, a wrong sentence in the Guide or a clear bug. Just send a pull request.

**For anything bigger, open an issue first** and wait for an answer. wellkept is made by one person, and I'd hate to say no to a week of your work.

## Set it up

You need [uv](https://docs.astral.sh/uv/), Git, Node.js 20.9 or newer, and Linux or WSL for the scripts.

```sh
git clone https://github.com/HafizFasih/wellkept
cd wellkept
uv sync
npm --prefix web ci
./scripts/build.sh     # builds the dashboard
./scripts/check.sh     # every test, the types and the leak check
uv run wellkept start
```

wellkept shows your real `~/.claude`. When you try something that changes files, use a copy.

## The rules of the code

- **Reading comes first.** A change to someone's files shows the exact difference, keeps a copy, asks, and can be undone.
- **Never** open `.credentials.json`. Read `~/.claude.json` only through `parse/claude_json.py`, which leaves the account data out, and never write it.
- **No network, no telemetry, no AI** inside the tool. The one exception is `updates.py`: off until someone switches it on.
- **Windows and WSL** both have to work.
- Claude Code's files are internal and change. Read them carefully, and never write a shape you haven't tried on a copy.
- A fix comes with a test that fails without it.
- **No real data in the repository.** No chats, names, paths or keys of yours, in tests and screenshots too.

## Your contribution and the licence

wellkept is free under the [AGPL-3.0](LICENSE). I may one day also offer it under a second, commercial licence, to pay for the work on it. For that I need your permission, so every pull request needs this agreement:

> **Contributor agreement, version 1**
>
> 1. "You" are the person who sends the contribution. "The maintainer" is Hafiz Fasih. "Contribution" is everything you send to this project to be included in it.
> 2. You keep the copyright in your contribution.
> 3. You give the maintainer a permanent, worldwide, free, non-exclusive and irrevocable licence to use, copy, change, publish and pass on your contribution, and to license it to others under any terms, including commercial ones.
> 4. You give the maintainer, and everyone who receives the project from the maintainer, the same kind of licence for any patents of yours that your contribution needs.
> 5. If the maintainer publishes your contribution, it will also be available under the AGPL-3.0.
> 6. You wrote the contribution yourself, or you have the right to send it under these terms. If your employer has rights in it, you have their permission. If parts come from elsewhere, you say so.
> 7. You give the contribution as it is, without any warranty.

To agree, write this in your pull request:

> I agree to the contributor agreement, version 1, in CONTRIBUTING.md.
