---
description: Sharing posts on Mastodon, replies from there, webmentions from other blogs, and blocking.
---

# Reactions and Mastodon

Chapisho has no comment form.
Instead, it connects your blog with the places where people already talk about it.

| | What Chapisho does |
| --- | --- |
| **Mastodon** | Shares your posts there, and shows the replies, likes and shares below them. You can answer from the studio. |
| **[Webmentions](#webmentions)** | Messages between blogs about links. Your blog shows who links to your posts and pages, and tells other blogs when you link to them. |
| **Bluesky** | Coming soon: sharing posts and showing replies, as for Mastodon. |

Posts from Mastodon, Bluesky and X can also [stand in your text](embeds.md) as cards.
That needs no connected account.

## On the blog

![Two replies from Mastodon and an answer of the blog below a post](../assets/shots/reactions-light.webp#only-light)
![Two replies from Mastodon and an answer of the blog below a post](../assets/shots/reactions-dark.webp#only-dark)

Readers find the reactions below each post:

- Replies from Mastodon, in the order of the conversation, with your answers between them.
- The number of likes and shares on Mastodon, without names.
- Links from other blogs.

**Reply on Mastodon** leads readers to your post there, where they can join in with their own account.

## Connect Mastodon

Only admins can connect an account.
A blog has one, and each blog can have its own.

1. Open **Settings > Networks > Mastodon**, and enter your server, such as `mastodon.social`.
2. Your server asks whether Chapisho may read and write posts.
   Allow it, and it leads you back.

![The page Mastodon with a connected account](../assets/shots/mastodon-settings-light.webp#only-light)
![The page Mastodon with a connected account](../assets/shots/mastodon-settings-dark.webp#only-dark)

**Disconnect** ends the connection.
The blog then shares no posts and collects no reactions.
What is already on Mastodon stays there, and the blog keeps the replies it has.

If your server no longer accepts the connection, this page says so.
Disconnect the account then, and connect it again.

### The blog's name below shared links

When somebody shares a link to your blog, Mastodon can name the account of the blog below it.
The account has to allow your domain first.
The page **Mastodon** shows the domain and leads to the setting.

If the blog shows authors, Mastodon can [name the author](team.md#your-name-on-mastodon) instead.

## Share a post

Once an account is connected, new posts are shared when you publish them.
The details of a post show what will appear:

![The section Mastodon in the details of a post](../assets/shots/mastodon-details-light.webp#only-light){ width="383" }
![The section Mastodon in the details of a post](../assets/shots/mastodon-details-dark.webp#only-dark){ width="383" }

- **Share on Mastodon** decides about this post.
  For all new posts, the choice is **Share new posts** under **Settings > Networks > Mastodon**.
- **Change the text** replaces the text with your own.

Without a text of your own, it depends on the kind of the post:

| Kind | What appears on Mastodon |
| --- | --- |
| Article | Title, excerpt and a link |
| Note | The text with up to four images |
| Photo | The text with up to four images and a link |
| Link | Your comment and the link to the other page |

The tags of the post follow as hashtags.
A text over 500 characters is cut, with a link to the blog.

You can also answer somebody else's post on Mastodon with a post of your blog.
Enter its address in the details under **Reaction to another site**, and yours appears there as a reply.
This needs **Share on Mastodon**, and the kind **Reply**.
A post that is on Mastodon already does not become a reply later.

### Which posts are shared

- A planned post is shared when it appears.
- Posts from before the connection are shared only if you turn it on in their details.
- Posts that are readable only with the link are never shared, and neither are pages or posts of a blog with a password.

### Later changes

| In the studio | On Mastodon |
| --- | --- |
| **Update** | The post changes too. |
| **Unpublish** | The post is deleted, together with its likes and replies. |
| Move to the trash | The post stays, in case you restore yours. |
| Delete for good | The post is deleted. This also happens after 30 days in the trash. |

If Mastodon does not answer, Chapisho tries again several times within an hour.
If that does not help, the details of the post name the problem.

## Check reactions

Editors and admins find new reactions on the page **Reactions**.
The sidebar counts those that wait for an approval.

![Two replies and a webmention that wait for an approval](../assets/shots/reactions-waiting-light.webp#only-light)
![Two replies and a webmention that wait for an approval](../assets/shots/reactions-waiting-dark.webp#only-dark)

- The first reply of a person on Mastodon waits for your approval.
  Later ones appear immediately.
- The first webmention of a site waits too, and later ones from there appear immediately.
- Likes and shares from Mastodon count immediately.
- Private replies never appear, neither on the blog nor in the studio.

The buttons beside each reaction:

| Button | What happens |
| --- | --- |
| Approve | The reaction appears on the blog. |
| Answer | Opens a field for your answer. Only replies from Mastodon have it. |
| Hide | The blog does not show the reaction. You can show it again later. |
| Block | Deletes everything from this person or site, and refuses new reactions. |
| Delete | A reply from Mastodon does not come back. Another blog may send its webmention again, so hide that one instead. |

To approve, hide or delete several at once, select them first.
What you decided on is under **Checked**, where you can change your mind.

### When reactions arrive

Chapisho asks your Mastodon server every five minutes for new replies, likes and shares.

Mastodon does not report everything that way.
If somebody edits or deletes a reply, takes back a like, or answers another person below your post, Chapisho finds it when it looks at the whole conversation.
How often it does that depends on the age of the post or of its newest reply, whichever is younger:

| Age | Chapisho looks |
| --- | --- |
| Up to 2 days | Every 30 minutes |
| Up to 2 weeks | Every 6 hours |
| Up to 60 days | Once a day |
| Older | Once a week |

A new reply to an old post therefore brings it back to every 30 minutes.

### Answer a reply

![The field for an answer to a reply](../assets/shots/reactions-answer-light.webp#only-light)
![The field for an answer to a reply](../assets/shots/reactions-answer-dark.webp#only-dark)

Your answer comes from the account of the blog.
It appears on Mastodon and on the blog, and approves the reply if that still waits.
Chapisho adds the name of the person, so that they learn about it.

Public answers that you write in another app appear on the blog too.
If you delete an answer of your own in the studio, it is also deleted on Mastodon.

### Blocked people and sites

They are under **Blocked sites**.
**Lift the block** lets new reactions in again, but does not bring back the deleted ones.

## Webmentions

A webmention is a message from one website to another: "This page links to yours."
Many blogs support it, and you need no account or setting for it.

- **When another blog links to you**, Chapisho visits the page and checks that the link is there.
  The webmention then waits for your approval on the page **Reactions**.
- **When you link to another blog**, Chapisho tells it, if that blog accepts webmentions.

On services such as Medium, many people write under one address.
Webmentions from there therefore wait for an approval each time, and you cannot block the whole service.

A blog with a password neither sends nor accepts webmentions, and the same holds for posts that are readable only with the link.
