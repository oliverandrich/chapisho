---
description: What a blog can do about AI bots, and what each choice sends them.
---

# AI bots

Each blog chooses under **Settings > Access > AI bots**.

![The page AI bots with Block chosen, and the switch for assistants below it](../assets/shots/settings-ai-bots-block-light.webp#only-light)
![The page AI bots with Block chosen, and the switch for assistants below it](../assets/shots/settings-ai-bots-block-dark.webp#only-dark)

| Choice | Pages | `robots.txt` | Markdown |
| --- | --- | --- | --- |
| Ignore | The same as for readers | Names no AI bot | No |
| Block | Refused with the status 403 | Asks them to stay away | No |
| Support | As Markdown | Names no AI bot | `/llms.txt` and `/<address>.md` |

## Who counts as an AI bot

Chapisho knows bots by the name that they send.
The names come from [django-bots](https://github.com/M4p4/django-bots), so an update of Chapisho brings new ones.

- Bots that collect texts for training
- Bots of AI search engines
- Assistants that fetch a page because somebody asked about it

With **Block**, a switch admits the assistants again.
Agents that open a page for a person count as readers.
Search engines such as Google are not AI bots, so your blog stays in their results.

## What this cannot do

A bot that claims to be a browser gets through.
If that is a problem, put a tool such as [Anubis](https://anubis.techaro.lol/) in front of Chapisho.
Its default rules also refuse the bots of blogs that support them.
