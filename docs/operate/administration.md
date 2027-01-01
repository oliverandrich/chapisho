---
description: Accounts, background tasks and themes for the whole installation.
---

# Global administration

Superadmins find these pages at the end of the sidebar.
Chapisho asks for the passkey before it opens them.

## Accounts

The page lists everybody with an account, their roles and their last sign-in.

| Action | What happens |
| --- | --- |
| Make a superadmin | The person may do everything on every blog |
| Block | They are signed out at once and cannot sign in. Their posts stay. |
| Delete | The account is gone. The posts stay without an author. |

You cannot change your own account here, so at least one superadmin always remains.
New people join through an [invitation](../guide/team.md#invite-somebody).

## Background tasks

Chapisho shares posts, collects reactions and tidies up by itself.
**Regular tasks** shows when each task ran last and when it runs next.
You can run it now, pause it or change its times.

**Failures** lists what went wrong in the last two weeks.
The sidebar counts these entries until you delete them.
"Interrupted, probably by a restart" needs no action if the task runs again by itself.

## Themes

Uploaded themes may not bring programs of their own.
A switch on this page lets superadmins upload themes with [plugins for Tailwind](../themes/styles.md#with-tailwind-css).
Such a plugin runs on the server with the rights of Chapisho, so turn the switch on only for an upload that you trust.

## Delete a blog

**Delete the site** is in the settings of the site, under **Site administration**, **Blog**, then **General**.
It asks for the name and removes everything in the blog for good.

## On the command line

| Command | What it does |
| --- | --- |
| `claim` | Prints an invitation for the first account |
| `check --deploy` | Checks the settings |

```sh
docker compose exec web chapisho check --deploy
```
