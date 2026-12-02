# Visa2AU — WHV 462 (Philippines) : pack Mermaid en français

Traduction du pack anglais (`WHV-462-mermaid-pack.md`) pour la page
`/fr/blog/philippines-whv-462-ballot-2026-27`.

Règle : **les noms de statut dans ImmiAccount restent en anglais** (Draft,
Received, Selected, Expired, Lodged, Granted, Refused) — le client les voit ainsi
à l'écran, et traduire le mot le perdrait. Les explications sont en français.

Cuisson : `python3 scripts/mermaid_bake.py fr` → `whv-462-*-fr.svg/.png`.

## 1. Calendrier du tirage (Gantt)

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","secondaryColor":"#F5F7FA",
"tertiaryColor":"#FFFFFF","lineColor":"#94A3B8","textColor":"#0F172A",
"taskBkgColor":"#1E6BB8","taskTextColor":"#FFFFFF","taskTextDarkColor":"#FFFFFF",
"taskBorderColor":"#1A2744","activeTaskBkgColor":"#F0A000","activeTaskBorderColor":"#8A5A00",
"sectionBkgColor":"#F5F7FA","altSectionBkgColor":"#EEF3F9","sectionBkgColor2":"#F5F7FA",
"gridColor":"#E2E8F0","axisFormat":"%b %Y","titleColor":"#1A2744","fontSize":"15px"
}}}%%
gantt
    title Work and Holiday 462 (Philippines) — tirage 2026–27
    dateFormat YYYY-MM-DD
    axisFormat %b %y
    todayMarker off
    section Inscription
    Tirage ouvert — inscription dans ImmiAccount :2026-12-01, 61d
    Clôture des inscriptions — minuit AEST :milestone, 2027-01-31, 0d
    section Sélection
    Premier tour de sélection — 8 février 2027 :milestone, 2027-02-08, 0d
    Deuxième tour de sélection — 22 février 2027 :milestone, 2027-02-22, 0d
    Tours suivants — à la discrétion de Home Affairs :2027-02-22, 67d
    Clôture du tirage — plus aucune sélection :milestone, 2027-04-30, 0d
    section Après la sélection
    28 jours pour déposer — puis frais de 840 AUD :2027-02-08, 28d
    Décision attendue — environ 3 mois :2027-03-08, 42d
    Entrée en Australie — dans les 12 mois suivant l'octroi :2027-05-04, 365d
```

## 2. Les quatre étapes (flowchart) — visuel du haut de l'article

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","primaryBorderColor":"#1E6BB8",
"mainBkg":"#E8F0FA","nodeBorder":"#1E6BB8","nodeTextColor":"#0F172A",
"lineColor":"#94A3B8","textColor":"#0F172A","secondaryColor":"#F5F7FA",
"tertiaryColor":"#FFFFFF","fontSize":"15px"
}}}%%
flowchart TD
    Start([Passeport philippin<br/>18–30 ans, premier WHV]):::start
    Register[S'inscrire dans ImmiAccount<br/>payer 25 AUD]:::action
    Received[Statut : Received<br/>vous êtes dans le tirage]:::state
    Pick{Sélection aléatoire<br/>8 et 22 février 2027}:::decision
    Selected[28 jours calendaires pour déposer<br/>vous devez être hors d'Australie]:::action
    Outcome[Évaluation des critères<br/>âge, études, anglais, fonds]:::state
    Granted[Visa accordé<br/>décision sous 3 mois environ]:::grant
    NotPicked[Rester dans le tirage jusqu'au 30 avril 2027<br/>nouvelle tentative l'an prochain]:::terminal
    Draft[Resté en brouillon<br/>aucun paiement]:::terminal
    NotIn[Pas dans le tirage du tout]:::terminal

    Start --> Register
    Register -->|payé et soumis avant le 31 janv. 2027| Received
    Register -->|brouillon non payé| Draft
    Draft --> NotIn
    Received --> Pick
    Pick -->|sélectionné| Selected
    Pick -->|non sélectionné| NotPicked
    Selected --> Outcome
    Outcome --> Granted

    classDef start fill:#1A2744,stroke:#1A2744,color:#FFFFFF
    classDef action fill:#E8F0FA,stroke:#1E6BB8,stroke-width:1.5px,color:#0F172A
    classDef state fill:#1E6BB8,stroke:#1A2744,stroke-width:1.5px,color:#FFFFFF
    classDef decision fill:#FFF3DC,stroke:#F0A000,stroke-width:1.5px,color:#0F172A
    classDef grant fill:#1A2744,stroke:#1A2744,color:#FFFFFF
    classDef terminal fill:#F5F7FA,stroke:#94A3B8,color:#475569,stroke-dasharray:4 3
```

## 3. Arbre des critères (flowchart) — pour la section des critères

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","primaryBorderColor":"#1E6BB8",
"mainBkg":"#E8F0FA","nodeBorder":"#1E6BB8","nodeTextColor":"#0F172A",
"lineColor":"#94A3B8","textColor":"#0F172A","secondaryColor":"#F5F7FA",
"tertiaryColor":"#FFFFFF","fontSize":"15px"
}}}%%
flowchart TD
    Age{18–30 ans<br/>à l'inscription et au dépôt}:::decision
    TooOld[Dépôt impossible]:::terminal
    Edu{Études}:::decision
    EduOk[Diplôme, certificat ou 2 ans<br/>d'études supérieures]:::state
    EduNo[Lycée ou Certificate I–IV<br/>non acceptés]:::terminal
    Eng{Functional English}:::decision
    EngTest[Test de moins de 12 mois<br/>IELTS 4,5 · PTE 24 · TOEFL 26]:::state
    EngNo[Test périmé ou passé en ligne<br/>et à domicile : non accepté]:::terminal
    Funds{Fonds}:::decision
    FundsOk[Environ 5 000 AUD<br/>plus le billet de retour]:::state
    FundsNo[Dépôt impossible]:::terminal
    Lodge[Dépôt sous 28 jours calendaires<br/>uniquement hors d'Australie]:::action

    Age -->|non| TooOld
    Age -->|oui| Edu
    Edu -->|oui| EduOk
    Edu -->|non| EduNo
    EduOk --> Eng
    Eng -->|oui| EngTest
    Eng -->|non| EngNo
    EngTest --> Funds
    Funds -->|oui| FundsOk
    Funds -->|non| FundsNo
    FundsOk --> Lodge

    classDef action fill:#E8F0FA,stroke:#1E6BB8,stroke-width:1.5px,color:#0F172A
    classDef state fill:#1E6BB8,stroke:#1A2744,stroke-width:1.5px,color:#FFFFFF
    classDef decision fill:#FFF3DC,stroke:#F0A000,stroke-width:1.5px,color:#0F172A
    classDef terminal fill:#F5F7FA,stroke:#94A3B8,color:#475569,stroke-dasharray:4 3
```

## 4. Statuts de l'inscription (state diagram) — pour « Vérifiez votre statut »

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","primaryBorderColor":"#1E6BB8",
"mainBkg":"#E8F0FA","nodeBorder":"#1E6BB8","nodeTextColor":"#0F172A",
"lineColor":"#94A3B8","textColor":"#0F172A","edgeLabelBackground":"#FFFFFF",
"secondaryColor":"#F5F7FA","tertiaryColor":"#FFFFFF","titleColor":"#1A2744","fontSize":"15px"
}}}%%
stateDiagram-v2
    direction TB
    [*] --> Draft : commencer une inscription
    Draft --> Received : payer 25 AUD et soumettre
    Draft --> [*] : jamais entré dans le tirage
    Received --> Selected : sélectionné lors d'un tour
    Received --> Expired : tirage clos, 31 ans ou retrait
    Selected --> Lodged : déposer sous 28 jours
    Selected --> Expired : 28 jours sans dépôt
    Lodged --> Granted : décision de Home Affairs
    Lodged --> Refused : critères non remplis
    Granted --> [*]
    Refused --> [*]

    classDef open fill:#E8F0FA,stroke:#1E6BB8,stroke-width:1.5px,color:#0F172A
    classDef live fill:#1E6BB8,stroke:#1A2744,stroke-width:1.5px,color:#FFFFFF
    classDef win fill:#1A2744,stroke:#1A2744,color:#FFFFFF
    classDef end fill:#F5F7FA,stroke:#94A3B8,color:#475569,stroke-dasharray:4 3
    class Draft open
    class Received live
    class Selected live
    class Lodged live
    class Granted win
    class Expired end
    class Refused end
```
