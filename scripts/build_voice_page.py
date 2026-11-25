#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate /voice-assistant, /ru/voice-assistant and /fr/voice-assistant.

    python3 scripts/build_voice_page.py [--check]

The voice assistant needs a page that says what it is and what it is NOT, in the
language of the page the caller is reading. The page is generated (not hand
edited) because build_locale_pages.py re-emits locale pages and align_seo_meta.py
rewrites <head>: this script runs AFTER both and owns the whole file, so a
rebuild cannot silently revert it.

Each page is rendered from an existing shell of the same language (so the nav,
footer, search palette and the lazy voice loader stay identical) with <main>
replaced and title/description/canonical/hreflang/og:* rewritten for the page.
Refuses to write when the shell is missing a required marker.
"""
import argparse
import html as htmlmod
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")

SHELL = {"en": "team.html", "ru": "ru/team.html", "fr": "fr/team.html"}
SLUG = "voice-assistant"
UPDATED = "2026-11-25"

META = {
    "en": {
        "path": "/voice-assistant",
        "title": "AI Voice Assistant — How It Works | Visa2AU",
        "desc": ("Talk to the Visa2AU AI voice assistant in English, Russian or French. "
                 "What it can explain, what it cannot decide, how your details are handled, "
                 "and how to reach a MARN-registered agent."),
        "og_title": "AI Voice Assistant — How It Works | Visa2AU",
        "lang": "en",
        "lang_name": "English",
    },
    "ru": {
        "path": "/ru/voice-assistant",
        "title": "Голосовой AI-помощник — как он работает | Visa2AU",
        "desc": ("Голосовой AI-помощник Visa2AU: на английском, русском и французском. "
                 "Что он объясняет, чего он не решает, как обрабатываются ваши данные и как "
                 "связаться с зарегистрированным миграционным агентом."),
        "og_title": "Голосовой AI-помощник — как он работает | Visa2AU",
        "lang": "ru",
        "lang_name": "Русский",
    },
    "fr": {
        "path": "/fr/voice-assistant",
        "title": "Assistant vocal IA — comment il fonctionne | Visa2AU",
        "desc": ("Parlez à l’assistant vocal IA de Visa2AU en anglais, russe ou français. "
                 "Ce qu’il peut expliquer, ce qu’il ne décide pas, le traitement de vos "
                 "données et comment joindre un agent de migration enregistré."),
        "og_title": "Assistant vocal IA — comment il fonctionne | Visa2AU",
        "lang": "fr",
        "lang_name": "Français",
    },
}

COPY = {
    "en": {
        "eyebrow": "AI voice assistant",
        "h1": "Talk to us.<br><span class=\"text-gold-400\">Then talk to a human.</span>",
        "lead": ("Our voice assistant is an AI that knows every page of this site. It explains how a "
                 "visa works in general, opens the page you need on your screen while you stay on the "
                 "call, and passes your details to a registered migration agent. It does not give "
                 "immigration advice — that is the agent's job, and it is the reason the call exists."),
        "cta": "Start the voice call",
        "cta_note": ("Works in your browser. Allow the microphone when asked. No app, no account. "
                     "Up to 6 minutes per call, available around the clock."),
        "fallback": "If the call will not start, call us on +61 2 9136 2462 or email info@visa2.au.",
        "s1": "What it can do",
        "s1_items": [
            ("Explain a pathway in general", "Partner, parent, employer-sponsored, skilled, student, visitor, work and holiday, citizenship — the stages, the usual processing time and what applicants normally have to produce."),
            ("Open the right page for you", "Ask it to show you a page and it opens on your screen without ending the call — in the language you are reading the site in."),
            ("Take your details for a callback", "Your name, what you are asking about, one line on your situation, and an email or messenger. A minimum lead is a name plus one way to reach you."),
            ("Explain the consultation", "A consultation with a registered agent is AUD 330 per hour, pro rata. Most visa matters are then quoted as a fixed professional fee before you commit, with government charges itemised separately."),
            ("Treat urgent cases as urgent", "A refusal, a s 56 request, a Notice of Intention to Consider Cancellation or a letter with a deadline: it captures your contact details first and a registered agent calls you back as a priority."),
        ],
        "s2": "What it cannot do",
        "s2_items": [
            ("It cannot give immigration advice", "No eligibility opinion, no case assessment, no strategy, no estimate of your chances. That is legal work reserved for a MARN-registered migration agent."),
            ("It cannot guarantee an outcome", "Only the Department of Home Affairs decides an application. Nobody at Visa2AU can promise a grant, and anyone who does should worry you."),
            ("It will not invent a number", "Fees, thresholds and processing times change constantly — Australian visa fees rose sharply on 1 July 2026. If it does not have a figure, it says so and offers a page or a consultation instead."),
            ("It will never ask for sensitive identifiers", "No passport numbers, no card numbers, no passwords, no images of ID documents. Contact details only."),
            ("It is not a lawyer, doctor or financial adviser", "For legal, medical or financial advice you need the appropriate professional."),
        ],
        "s3": "Languages, length and privacy",
        "s3_items": [
            ("Three languages", "English, Russian and French. The call starts in the language of the page you are on, and you can ask it to switch mid-conversation."),
            ("Six minutes, any hour", "A call runs up to six minutes. There is no queue and no business-hours restriction."),
            ("A transcript is kept", "The call is transcribed and the transcript is emailed to our team so an agent can follow up. Never say anything to it you would not put in an email."),
            ("Contact details only", "It collects your name and how to reach you. If you want your details removed, email info@visa2.au and we will delete them."),
        ],
        "s4": "Who you are actually talking to",
        "s4_body": ("The assistant is software. If you ask, it will tell you so. It is the front desk of "
                    "Visa2AU Pty Ltd (ABN 36 676 512 397), a registered migration agency: Natasha Arens "
                    "(MARN 0534230) and Sergey Vinnichenko (MARN 2418663), Level 17, 1 Denison Street, "
                    "North Sydney NSW 2060. Only those registered agents can advise on your case — the "
                    "assistant's job is to get you to one of them with the right information."),
        "next": "Next steps",
        "n1": "Book a consultation with a registered agent",
        "n2": "See professional fees and government charges",
        "n3": "Browse every visa we handle",
        "n4": "Urgent case — refusal, s 56 or a deadline",
        "foot": "General information only. The assistant is not a migration agent and cannot give immigration advice.",
    },
    "ru": {
        "eyebrow": "Голосовой AI-помощник",
        "h1": "Поговорите с нами.<br><span class=\"text-gold-400\">Потом — с человеком.</span>",
        "lead": ("Наш голосовой помощник — это AI, который знает каждую страницу сайта. Он объясняет, "
                 "как в целом устроена виза, открывает нужную страницу на вашем экране, не прерывая "
                 "звонок, и передаёт ваши данные зарегистрированному миграционному агенту. "
                 "Он не даёт иммиграционных консультаций — это работа агента, ради неё звонок и нужен."),
        "cta": "Начать голосовой звонок",
        "cta_note": ("Работает в браузере. Разрешите доступ к микрофону, когда браузер спросит. "
                     "Без приложения и без аккаунта. До 6 минут за звонок, круглосуточно."),
        "fallback": "Если звонок не начинается, позвоните нам: +61 2 9136 2462 или напишите info@visa2.au.",
        "s1": "Что он умеет",
        "s1_items": [
            ("Объяснить путь в целом", "Партнёрские визы, родительские, спонсорство работодателя, skilled, студенческие, туристические, work and holiday, гражданство — этапы, обычные сроки и что applicant обычно должен подготовить."),
            ("Открыть нужную страницу", "Попросите показать страницу — она откроется на вашем экране, а звонок не прервётся. На языке, на котором вы читаете сайт."),
            ("Принять данные для обратной связи", "Имя, вопрос, одна строка о вашей ситуации, email или мессенджер. Минимум — имя и один способ связи."),
            ("Объяснить консультацию", "Консультация зарегистрированного агента — 330 AUD в час, pro rata. По большинству дел затем даётся фиксированная профессиональная стоимость до начала работы, госпошлины указываются отдельно."),
            ("Срочные случаи — в приоритете", "Отказ, запрос s 56, Notice of Intention to Consider Cancellation, письмо со сроком: помощник сначала фиксирует контакты, и зарегистрированный агент связывается с вами в приоритетном порядке."),
        ],
        "s2": "Чего он не может",
        "s2_items": [
            ("Он не даёт иммиграционных консультаций", "Ни оценки шансов, ни разбора кейса, ни стратегии, ни вероятности отказа или одобрения. Это юридическая работа, которую по закону выполняет только зарегистрированный агент (MARN)."),
            ("Он не гарантирует результат", "Решение принимает только Department of Home Affairs. Никто в Visa2AU не может обещать грант — и если кто-то обещает, это должно насторожить."),
            ("Он не выдумывает цифры", "Пошлины, пороги и сроки меняются постоянно — госпошлины Австралии заметно выросли с 1 июля 2026. Если цифры нет, помощник так и скажет и предложит страницу или консультацию."),
            ("Он никогда не просит чувствительные данные", "Ни номер паспорта, ни номер карты, ни пароли, ни фото документов. Только контактные данные."),
            ("Он не юрист, не врач и не финансовый советник", "Для юридической, медицинской или финансовой консультации нужен соответствующий специалист."),
        ],
        "s3": "Языки, длительность и конфиденциальность",
        "s3_items": [
            ("Три языка", "Английский, русский и французский. Звонок начинается на языке страницы, с которой вы звоните, и язык можно попросить поменять по ходу разговора."),
            ("Шесть минут, в любое время", "Звонок длится до шести минут. Очереди и ограничений по часам работы нет."),
            ("Транскрипт сохраняется", "Звонок расшифровывается, и транскрипт приходит нашей команде по email, чтобы агент мог продолжить. Не говорите помощнику того, чего не написали бы в письме."),
            ("Только контактные данные", "Он собирает имя и способ связи. Если хотите удалить данные, напишите на info@visa2.au — мы их удалим."),
        ],
        "s4": "С кем вы на самом деле говорите",
        "s4_body": ("Помощник — это программа. Если спросить, он это подтвердит. Это «стойка регистрации» "
                    "Visa2AU Pty Ltd (ABN 36 676 512 397), зарегистрированного миграционного агентства: "
                    "Наташа Аренс (MARN 0534230) и Сергей Винниченко (MARN 2418663), Level 17, "
                    "1 Denison Street, North Sydney NSW 2060. Консультировать по вашему делу могут только "
                    "эти зарегистрированные агенты — задача помощника передать вас одному из них с нужной информацией."),
        "next": "Что дальше",
        "n1": "Записаться на консультацию к зарегистрированному агенту",
        "n2": "Посмотреть профессиональные и государственные пошлины",
        "n3": "Посмотреть все визы, с которыми мы работаем",
        "n4": "Срочный случай — отказ, s 56 или срок",
        "foot": "Только общая информация. Помощник не является миграционным агентом и не даёт иммиграционных консультаций.",
    },
    "fr": {
        "eyebrow": "Assistant vocal IA",
        "h1": "Parlez-nous.<br><span class=\"text-gold-400\">Puis parlez à un humain.</span>",
        "lead": ("Notre assistant vocal est une IA qui connaît toutes les pages de ce site. Il explique "
                 "le fonctionnement général d’un visa, ouvre sur votre écran la page dont vous avez besoin "
                 "sans interrompre l’appel, et transmet vos coordonnées à un agent de migration "
                 "enregistré. Il ne donne pas de conseil en immigration : c’est le travail de l’agent, "
                 "et c’est la raison de l’appel."),
        "cta": "Démarrer l’appel vocal",
        "cta_note": ("Fonctionne dans votre navigateur. Autorisez le microphone lorsque demandé. "
                     "Sans application ni compte. Jusqu’à 6 minutes par appel, 24 h/24."),
        "fallback": "Si l’appel ne démarre pas, appelez le +61 2 9136 2462 ou écrivez à info@visa2.au.",
        "s1": "Ce qu’il peut faire",
        "s1_items": [
            ("Expliquer une voie en général", "Visa de partenaire, de parent, parrainage employeur, skilled, étudiant, visiteur, work and holiday, citoyenneté : les étapes, les délais habituels et les pièces que le demandeur doit normalement produire."),
            ("Ouvrir la bonne page", "Demandez-lui une page : elle s’ouvre sur votre écran sans couper l’appel, dans la langue du site que vous lisez."),
            ("Recueillir vos coordonnées", "Votre nom, votre question, une ligne sur votre situation, un email ou une messagerie. Le minimum : un nom et un moyen de vous joindre."),
            ("Expliquer la consultation", "Une consultation avec un agent enregistré coûte 330 AUD par heure, au prorata. La plupart des dossiers sont ensuite devisés en honoraires fixes avant tout engagement, frais gouvernementaux détaillés à part."),
            ("Traiter l’urgent en urgent", "Refus, demande s 56, Notice of Intention to Consider Cancellation ou courrier avec échéance : il prend d’abord vos coordonnées et un agent enregistré vous rappelle en priorité."),
        ],
        "s2": "Ce qu’il ne peut pas faire",
        "s2_items": [
            ("Il ne donne pas de conseil en immigration", "Aucune opinion d’éligibilité, aucune évaluation de dossier, aucune stratégie, aucune estimation de vos chances. C’est un travail juridique réservé à un agent de migration enregistré (MARN)."),
            ("Il ne garantit aucun résultat", "Seul le Department of Home Affairs décide. Personne chez Visa2AU ne peut promettre un visa, et quiconque le fait doit vous inquiéter."),
            ("Il n’invente pas de chiffre", "Les frais, seuils et délais changent sans cesse — les frais de visa australiens ont fortement augmenté le 1er juillet 2026. S’il n’a pas le chiffre, il le dit et propose une page ou une consultation."),
            ("Il ne demande jamais de données sensibles", "Ni numéro de passeport, ni numéro de carte, ni mot de passe, ni photo de document d’identité. Uniquement vos coordonnées."),
            ("Il n’est ni juriste, ni médecin, ni conseiller financier", "Pour un conseil juridique, médical ou financier, il faut le professionnel compétent."),
        ],
        "s3": "Langues, durée et confidentialité",
        "s3_items": [
            ("Trois langues", "Anglais, russe et français. L’appel démarre dans la langue de la page d’où vous appelez, et vous pouvez demander à changer en cours de conversation."),
            ("Six minutes, à toute heure", "Un appel dure jusqu’à six minutes. Sans file d’attente ni horaires d’ouverture."),
            ("Une transcription est conservée", "L’appel est transcrit et la transcription est envoyée par email à notre équipe pour qu’un agent puisse suivre. Ne dites rien à l’assistant que vous n’écririez pas dans un email."),
            ("Coordonnées uniquement", "Il recueille votre nom et un moyen de vous joindre. Pour faire supprimer vos données, écrivez à info@visa2.au."),
        ],
        "s4": "À qui vous parlez réellement",
        "s4_body": ("L’assistant est un logiciel. Si vous le demandez, il vous le dira. C’est l’accueil de "
                    "Visa2AU Pty Ltd (ABN 36 676 512 397), une agence de migration enregistrée : "
                    "Natasha Arens (MARN 0534230) et Sergey Vinnichenko (MARN 2418663), Level 17, "
                    "1 Denison Street, North Sydney NSW 2060. Seuls ces agents enregistrés peuvent "
                    "conseiller sur votre dossier — le rôle de l’assistant est de vous transmettre à l’un "
                    "d’eux avec les bonnes informations."),
        "next": "Prochaines étapes",
        "n1": "Réserver une consultation avec un agent enregistré",
        "n2": "Voir les honoraires et les frais gouvernementaux",
        "n3": "Parcourir tous les visas que nous traitons",
        "n4": "Cas urgent — refus, s 56 ou échéance",
        "foot": "Information générale uniquement. L’assistant n’est pas un agent de migration et ne donne pas de conseil en immigration.",
    },
}

LINKS = {
    "en": ("/contact", "/pricing", "/visas", "/urgent-visa-help"),
    "ru": ("/ru/contact", "/ru/pricing", "/ru/visas", "/ru/urgent-visa-help"),
    "fr": ("/fr/contact", "/fr/pricing", "/fr/visas", "/fr/urgent-visa-help"),
}
NEXT: dict[str, tuple[str, str, str, str | None]] = {   # fall back to the language root when a locale twin is absent
    "ru": ("/ru/contact", "/ru/pricing", "/ru/visas", None),
    "fr": ("/fr/contact", "/fr/pricing", "/fr/visas", None),
}
NEXT["en"] = ("/contact", "/pricing", "/visas", "/urgent-visa-help")


def esc(s):
    return htmlmod.escape(s, quote=False)


def main_section(lang):
    c = COPY[lang]
    n = NEXT[lang]
    rows = "\n".join(
        f'<li class="reveal rounded-2xl border border-navy-800/10 bg-white p-6 dark:border-white/10 dark:bg-navy-900">'
        f'<h3 class="font-display text-lg font-bold">{esc(t)}</h3>'
        f'<p class="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300">{esc(d)}</p></li>'
        for t, d in c["s1_items"])
    rows2 = "\n".join(
        f'<li class="reveal rounded-2xl border border-navy-800/10 bg-white p-6 dark:border-white/10 dark:bg-navy-900">'
        f'<h3 class="font-display text-lg font-bold">{esc(t)}</h3>'
        f'<p class="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300">{esc(d)}</p></li>'
        for t, d in c["s2_items"])
    rows3 = "\n".join(
        f'<li class="reveal rounded-2xl border border-navy-800/10 bg-white p-6 dark:border-white/10 dark:bg-navy-900">'
        f'<h3 class="font-display text-lg font-bold">{esc(t)}</h3>'
        f'<p class="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300">{esc(d)}</p></li>'
        for t, d in c["s3_items"])
    nexts = "\n".join(
        f'<li><a href="{esc(href)}" class="font-medium text-cobalt-500 transition hover:text-cobalt-400 dark:text-gold-400">'
        f'{esc(label)}</a></li>'
        for href, label in zip(n, (c["n1"], c["n2"], c["n3"], c["n4"])) if href)
    return f'''<main id="main">
  <section class="bg-gradient-to-br from-navy-900 via-night to-navy-950 sec-pad text-paper">
    <div class="container-x max-w-3xl">
      <p class="eyebrow text-gold-400" style="color:#f0a000">{esc(c["eyebrow"])}</p>
      <h1 class="reveal mt-5 font-display text-4xl font-bold tracking-tight md:text-5xl">{c["h1"]}</h1>
      <p class="reveal reveal-d1 mt-6 text-lg leading-relaxed text-paper/75">{esc(c["lead"])}</p>
      <div class="reveal reveal-d2 mt-9">
        <button id="voice-cta" type="button" class="btn-primary" data-enabled="1">
          <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"></path><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"></path></svg>
          {esc(c["cta"])}
        </button>
        <p class="mt-5 max-w-md text-xs leading-relaxed text-paper/60">{esc(c["cta_note"])}</p>
        <p class="mt-3 max-w-md text-xs leading-relaxed text-paper/50">{esc(c["fallback"])}</p>
      </div>
    </div>
  </section>

  <section class="sec-pad">
    <div class="container-x">
      <h2 class="reveal font-display text-3xl font-bold tracking-tight md:text-4xl">{esc(c["s1"])}</h2>
      <ul class="mt-8 grid gap-5 md:grid-cols-2">{rows}</ul>
    </div>
  </section>

  <section class="border-y border-navy-800/10 bg-tint-100 sec-pad dark:border-white/10 dark:bg-navy-950">
    <div class="container-x">
      <h2 class="reveal font-display text-3xl font-bold tracking-tight md:text-4xl">{esc(c["s2"])}</h2>
      <ul class="mt-8 grid gap-5 md:grid-cols-2">{rows2}</ul>
    </div>
  </section>

  <section class="sec-pad">
    <div class="container-x">
      <h2 class="reveal font-display text-3xl font-bold tracking-tight md:text-4xl">{esc(c["s3"])}</h2>
      <ul class="mt-8 grid gap-5 md:grid-cols-2">{rows3}</ul>
      <div class="reveal mt-10 max-w-3xl rounded-2xl border border-navy-800/10 bg-tint-100 p-6 text-sm leading-relaxed text-slate-700 dark:border-white/10 dark:bg-navy-900 dark:text-slate-300">
        <h2 class="font-display text-xl font-bold text-navy-800 dark:text-paper">{esc(c["s4"])}</h2>
        <p class="mt-3">{esc(c["s4_body"])}</p>
        <p class="mt-4 text-xs text-slate-500 dark:text-slate-400">{esc(c["foot"])}</p>
      </div>
    </div>
  </section>

  <section class="mx-auto max-w-5xl px-4 pb-16 lg:px-8">
    <div class="rounded-2xl border border-navy-800/10 bg-tint-100 p-6 dark:border-white/10 dark:bg-navy-950">
      <p class="font-tech text-xs font-semibold uppercase tracking-wider text-slate-400">{esc(c["next"])}</p>
      <ul class="mt-3 space-y-2.5 text-sm">{nexts}</ul>
    </div>
  </section>
</main>'''


def render(lang):
    meta = META[lang]
    shell_p = os.path.join(APP, SHELL[lang])
    with open(shell_p, encoding="utf-8") as fh:
        html = fh.read()
    for marker in ("<main", "</main>", "<title>", 'rel="canonical"', 'hreflang="x-default"'):
        if marker not in html:
            raise SystemExit(f"{SHELL[lang]}: shell is missing {marker!r}; refusing to write")

    # <main> — the only block we own.
    start = html.index("<main")
    end = html.index("</main>") + len("</main>")
    html = html[:start] + main_section(lang) + html[end:]

    # <title>
    html = re.sub(r"<title>.*?</title>", f"<title>{esc(meta['title'])}</title>", html, count=1, flags=re.S)
    # description + og
    html = re.sub(r'<meta name="description" content="[^"]*"\s*/?>',
                  f'<meta name="description" content="{htmlmod.escape(meta["desc"], quote=True)}">', html, count=1)
    html = re.sub(r'<meta property="og:title" content="[^"]*"\s*/?>',
                  f'<meta property="og:title" content="{htmlmod.escape(meta["og_title"], quote=True)}">', html, count=1)
    html = re.sub(r'<meta property="og:description" content="[^"]*"\s*/?>',
                  f'<meta property="og:description" content="{htmlmod.escape(meta["desc"], quote=True)}">', html, count=1)
    # canonical + og:url
    html = re.sub(r'<link rel="canonical" href="[^"]*"\s*/?>',
                  f'<link rel="canonical" href="https://visa2.au{meta["path"]}">', html, count=1)
    html = re.sub(r'<meta property="og:url" content="[^"]*"\s*/?>',
                  f'<meta property="og:url" content="https://visa2.au{meta["path"]}">', html, count=1)

    # hreflang set — delete every existing alternate and emit this page's set.
    html = re.sub(r'\s*<link rel="alternate" hreflang="[^"]*" href="[^"]*"\s*/?>', "", html)
    alts = "".join(
        f'<link rel="alternate" hreflang="{code}" href="https://visa2.au{META[code]["path"]}">'
        for code in ("en", "ru", "fr"))
    alts += '<link rel="alternate" hreflang="x-default" href="https://visa2.au/voice-assistant">'
    html = html.replace('<link rel="canonical"', alts + '\n<link rel="canonical"', 1)

    return html


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report drift instead of writing")
    a = ap.parse_args()
    drift = 0
    for lang in ("en", "ru", "fr"):
        out = render(lang)
        p = os.path.join(APP, META[lang]["path"].lstrip("/") + ".html")
        old = ""
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                old = fh.read()
        if old == out:
            continue
        drift += 1
        if a.check:
            print(f"drift: {os.path.relpath(p, ROOT)}")
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(out)
        print(f"wrote: {os.path.relpath(p, ROOT)} ({len(out)} bytes)")
    if a.check and drift:
        return 1
    if not drift:
        print("voice pages: up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
