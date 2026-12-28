---
description: Ask for a username and password before anyone can open Sakurarr.
---
Without a sign-in, anyone who can open Sakurarr can change the library. Turn it on unless a proxy in front of the app already asks who is there.

## Turn it on

1. Add both values under `environment` in your `compose.yaml`:

   ```yaml
       environment:
         AUTH_USERNAME: "your-name"
         AUTH_PASSWORD: "a long password"
   ```

2. Run `docker compose up -d`.
3. Open Sakurarr. It shows the sign-in page.

Sakurarr does not start if only one of the two is set.

> Use HTTPS when you sign in over the internet. Over plain HTTP the password is sent without protection.
{: .warning }

## Stay signed in

- **Remember me** keeps you signed in for 7 days after your last visit. Without it, you are signed out when you close the browser.
- To sign out, open the account menu at the top right and choose **Log out**.
- After 10 wrong passwords, signing in pauses for 5 minutes.

## Change or reset the password

Change `AUTH_PASSWORD` in `compose.yaml`, then run `docker compose up -d`. Changing either value signs everyone out.

## Monitors and scripts

Uptime monitors and scripts can send the same username and password with Basic Auth:

```
curl -u your-name http://localhost:18080/api/status
```
