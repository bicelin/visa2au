# Scheduling and publishing to social

`scripts/social_publish.py` builds a calendar from the CMS and publishes each post
to its language's channel, once. Nothing is hand-scheduled.

## Why not Postiz

[Postiz](https://github.com/gitroomhq/postiz-app) is the right tool for a team
running ten channels with a calendar UI, and it is a real deployment: Next.js app,
Postgres, Redis, Temporal and its UI, `pnpm`, ~4 services behind a proxy. For one
blog feeding three Telegram channels that is a large surface to keep patched.

There is also a specific conflict. **Postiz's Telegram provider connects by
long-polling `getUpdates`, and Telegram lets one process per bot token.** A Postiz
instance on the same token as the Hermes gateway would fight it for updates and the
logs would fill with `409 Conflict: terminated by other getUpdates`. Outbound
publishing needs `sendMessage`/`sendPhoto` only — no polling at all.

So: our own plan and ledger, Postiz kept as an adapter for the day there are five
channels and a client who wants to approve in a UI.

## Commands

```bash
python3 scripts/social_publish.py --calendar          # the schedule, with state
python3 scripts/social_publish.py --due --dry-run     # exact payloads, sends nothing
python3 scripts/social_publish.py --due               # send what is due (idempotent)
python3 scripts/social_publish.py --due --provider postiz --integration <id>
```

States in `--calendar`: `backlog` (dated before go-live, never auto-sent),
`scheduled`, `due`, `sent`, `no-date`.

## The four rules the code enforces

1. **Nothing dated before `SOCIAL_SINCE` (28 November 2026) is ever auto-sent.** The
   back catalogue is not a backlog: without this, the first cron run posts sixteen
   articles in three languages.
2. **A URL must return 200 before its post goes out.** A social post pointing at a
   404 is worse than a late post. `--skip-url-check` exists for staging only.
3. **Idempotency lives in `~/.hermes/state/social_ledger.json`**, keyed on slug +
   language + channel + a hash of the text — so a retitled post sends the new title,
   an unchanged one never repeats.
4. **The image must exist on disk before it is attached.** `sendPhoto` fails the
   whole message if Telegram cannot fetch the file, so a missing image sends text
   only instead of failing.

## Connecting Telegram (one-time, five minutes)

1. Message **@BotFather** in Telegram → `/newbot` → name it (e.g. *Visa2AU
   Publisher*) → username ending in `bot`.
2. Create the channels, e.g. `@visa2au`, `@visa2au_ru`, `@visa2au_fr`.
3. In each channel: **Administrators → Add Administrator →** the bot → allow
   *Post messages* and *Edit messages*. A bot cannot post to a channel it is not an
   administrator of — this is the step that fails silently if missed.
4. Store the token, never in the repo:
   ```bash
   printf '%s\n' "<token from BotFather>" > ~/.hermes/secrets/telegram_publisher_token
   chmod 600 ~/.hermes/secrets/telegram_publisher_token
   ```
5. Test one post, then check the channel:
   ```bash
   python3 scripts/social_publish.py --due --dry-run
   python3 scripts/social_publish.py --due --limit 1
   ```

Channel overrides: `TG_CHANNEL_EN`, `TG_CHANNEL_RU`, `TG_CHANNEL_FR`.

## Per-post copy

The message is derived — bold title, excerpt, link — so a retitled post sends the
new title. Override in the front matter when a post deserves bespoke copy:

```yaml
social:
  text: "Bespoke copy. {url} is replaced with the post's URL."
  photo: "false"        # text-only post
```

## Postiz, when there are five channels

```bash
printf '%s\n' "<api key>" > ~/.hermes/secrets/postiz_api_key && chmod 600 $_
curl -H "Authorization: $(cat ~/.hermes/secrets/postiz_api_key)" \
     https://api.postiz.com/public/v1/integrations      # collect integration ids
python3 scripts/social_publish.py --due --provider postiz --integration <id>
```

The public API is identical on Cloud and self-host — only `POSTIZ_BASE` changes —
so the plan, the ledger and the copy stay where they are.

## Comments and feedback: yes, but not with an agent auto-replying

Collecting is cheap and worth doing; **replying is a different risk**. This is a
migration practice, and an unguarded automatic reply on a public channel is legal
advice in front of an audience, in a jurisdiction where unregistered advice is an
offence.

The workable design, in order of value:

1. **Comments on, one thread per post.** Telegram channel comments give you a
   threaded discussion attached to the article. That is the cheapest feedback
   channel that exists and needs no infrastructure.
2. **Collect into a ledger, not into chat.** A daily cron reads new comments (Bot
   API `getUpdates` on the *discussion group*, or the channel's linked group) and
   writes them to a CSV in the same style as the reconciliation ledger: post,
   language, author, text, sentiment, whether it asks a question.
3. **The agent drafts, you send.** Replies are drafted into Drafts and held for
   approval — the same rule already used for client email. Nothing publishes
   automatically, and nothing that reads as advice goes out under the firm's name
   without a human reading it.
4. **Cluster, then write.** The ledger's job is to tell you which question keeps
   repeating. Three people asking "can I apply for a partner visa on a visitor
   visa" is an article, not three replies — and that article is `condition-8503`
   already.
5. **Never for refusals or cancellations.** Anything identifying a person, a
   refusal, a review deadline or a health matter belongs in a private channel with
   consent, not in a comment thread.
