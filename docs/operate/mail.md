---
description: Setting up mail for accounts that are named by email address.
---

# Mail

You only need mail if accounts are named by email address instead of a username.
Chapisho then sends invitations by mail, and a link when somebody changes their address.
Readers never get mail from Chapisho.

You do not need a mail server of your own.
The mailbox of your provider or a mail service is enough, as long as it offers SMTP.

!!! warning "Before the first account"

    You cannot change between usernames and email addresses once the first account exists.

## Settings

Add these lines to `.env` before you start Chapisho for the first time:

```sh
ACCOUNT_IDENTITY=email
EMAIL_URL=submission://user:password@mail.example.org:587
DEFAULT_FROM_EMAIL=chapisho@example.org
```

`DEFAULT_FROM_EMAIL` is the sender, and it has to be an address that your provider lets you send from.

## What `EMAIL_URL` means

A mail program asks for the server, the port, the user and the password in separate fields.
Chapisho takes them in a single line, which looks like a web address:

```text
submission://user:password@mail.example.org:587
```

| Part | What it is |
| --- | --- |
| `submission://` | The way to send mail over an encrypted connection. It is always the same. |
| `user` | The user name of your mailbox, often your whole email address |
| `:password` | The password, after a colon. Some providers want an app password here, which you create in your account there. |
| `@mail.example.org` | The server for outgoing mail, after an `@`. Providers call it "SMTP server". |
| `:587` | The port, after a colon |

Your provider lists these details in its help pages, mostly under "SMTP" or "Set up a mail program".

### The port

Most providers offer one of these two ports, or both:

| Port | End of the line | Providers call it |
| --- | --- | --- |
| 587 | `:587` | STARTTLS |
| 465 | `:465?ssl=true` | SSL or TLS |

With port 465, `?ssl=true` has to follow, because the connection is encrypted in another way there.

### Special characters

Characters such as `@` and `:` separate the parts of the line.
If your user or password contains one of them, write its code instead:

| Character | Code |
| --- | --- |
| `@` | `%40` |
| `:` | `%3A` |
| `/` | `%2F` |
| `?` | `%3F` |
| `#` | `%23` |
| `%` | `%25` |
| `$` | `%24` |

This is called [percent-encoding](https://en.wikipedia.org/wiki/Percent-encoding), and the article lists more codes.

### An example

Your provider names these details:

| Detail | Value |
| --- | --- |
| Server | `smtp.example.org` |
| Port | 465, SSL |
| User | `me@example.org` |
| Password | `blue#boat` |

The `@` in the user becomes `%40`, and the `#` in the password becomes `%23`:

```sh
EMAIL_URL=submission://me%40example.org:blue%23boat@smtp.example.org:465?ssl=true
```

### Everything that is possible

Chapisho reads the line with the library dj-email-url.
Its [documentation](https://github.com/migonzalvar/dj-email-url#supported-backends) lists every form and option.
It is written for developers, so skip its parts with Python code.

- `smtp://` sends without encryption, such as to a mail server in your own network.
- `?timeout=30` waits 30 seconds for the mail server instead of 10.
- `console:`, `file:`, `memory:` and `dummy:` send no mail.
  Chapisho refuses to start with them if accounts are named by address.

## Test

Once Chapisho runs, send a mail to yourself:

```sh
docker compose exec web chapisho sendtestemail you@example.org
```

If this fails, the last line of the output names the reason.
After a change of `.env`, run `docker compose up --detach --wait` before you try again.

## If something does not work

- **Chapisho does not start:** With `ACCOUNT_IDENTITY=email`, it refuses to start without `EMAIL_URL` and `DEFAULT_FROM_EMAIL`.
  `docker compose logs web` then shows `ithibati.E001`.
- **The test ends with `timed out`:** The port and `EMAIL_URL` do not fit together, or your hosting provider blocks the port.
- **An invitation could not be sent:** The studio shows its link instead, and you can pass it on yourself.
