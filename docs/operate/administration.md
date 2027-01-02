---
description: Accounts, background tasks and themes for the whole installation.
---

# Global administration

These pages are for the whole installation, not for a single blog.
Only superadmins can open them, at the end of the sidebar.
Whoever installs Chapisho creates the first account, which is a superadmin.
[Roles](../guide/team.md#roles) explains what the others may do.

If your last sign-in is a while ago, Chapisho asks for your passkey first.

## Accounts

The page lists everybody with an account, their roles and their last sign-in.
New people join through an [invitation](../guide/team.md#invite-somebody).

![The accounts of an installation, with the panel that blocks one or makes it a superadmin](../assets/shots/accounts-light.webp#only-light)
![The accounts of an installation, with the panel that blocks one or makes it a superadmin](../assets/shots/accounts-dark.webp#only-dark)

Click on a name to change the account:

| Action | What happens | The way back |
| --- | --- | --- |
| Make a superadmin | The person may do everything on every blog and open these pages | Take the superadmin rights |
| Block the account | The person is signed out immediately and cannot sign in. Their posts stay. | Unblock the account |

The bin at the end of the row deletes an account for good.
The posts of the person stay, without an author.

You cannot change your own account here, so at least one superadmin always remains.

## Background tasks

### Regular tasks

Chapisho shares posts, collects reactions, backs up the database and tidies up by itself.
**Regular tasks** shows when each task ran last and when it runs next.

![The regular tasks, with the panel that changes the times of the backup](../assets/shots/regular-tasks-light.webp#only-light)
![The regular tasks, with the panel that changes the times of the backup](../assets/shots/regular-tasks-dark.webp#only-dark)

Click on a task to change its times.
The buttons at the end of the row run it now or pause it.

You rarely need to change anything.
These are the tasks where you notice it:

| Task | Runs | If it runs less often |
| --- | --- | --- |
| Find posts to share on Mastodon | Every minute | Planned posts appear later on Mastodon |
| Collect reactions from Mastodon | Every 5 minutes | Replies and likes appear later |
| Update the pages of all blogs | Every minute | Planned posts appear later on the blog, if Caddy serves it from files |
| Back up the database | Daily at 02:30 | You lose more if you need the [dump](backup.md#the-nightly-dump) |

Most of the others delete what nobody needs any more, such as expired invitations.

### Failures

**Failures** lists what went wrong in the last two weeks.
The sidebar counts these entries until you delete them.

![Two failures: the disk was full during a backup, and a restart interrupted a task](../assets/shots/failures-light.webp#only-light)
![Two failures: the disk was full during a backup, and a restart interrupted a task](../assets/shots/failures-dark.webp#only-dark)

| Entry | What to do |
| --- | --- |
| "Interrupted, probably by a restart. The task runs again by itself." | Nothing. You can delete the entry. |
| Anything else | Read the reason in red. A click on the entry shows the whole error message. |

In the picture, the disk of the server was full, so there is no backup of that night.
Once there is room again, run the task under **Regular tasks**.

## Themes

A theme can bring code of two kinds:

- [JavaScript](../themes/javascript.md) runs in the browsers of the readers.
  If the blog has the same domain as the studio, a script can do there what the person who is signed in can do.
- [Tailwind plugins](../themes/styles.md#with-tailwind-css) run on your server while somebody uploads the theme.
  A plugin can read and change everything that Chapisho can.

Chapisho refuses these themes at first.
The switch **Themes may bring code** allows them, for uploads by superadmins only.
Turn it on only for a theme whose code you trust.
All other themes work without it.
