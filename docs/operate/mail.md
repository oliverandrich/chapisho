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

Your provider tells you the server, the port, the user and the password.
`DEFAULT_FROM_EMAIL` is the sender, and it has to be an address that your provider lets you send from.

`EMAIL_URL` depends on the port:

| Port | `EMAIL_URL` |
| --- | --- |
| 587 | `submission://user:password@mail.example.org:587` |
| 465 | `submission://user:password@mail.example.org:465?ssl=true` |

Some characters have a meaning of their own in an address.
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

The user `me@example.org` becomes `me%40example.org`.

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
