# Visa2AU — WHV 462 (Филиппины): пакет Mermaid на русском

Перевод английского пакета (`WHV-462-mermaid-pack.md`) для страницы
`/ru/blog/philippines-whv-462-ballot-2026-27`.

Правило: **названия статусов в ImmiAccount остаются английскими** (Draft,
Received, Selected, Expired, Lodged, Granted, Refused) — клиент видит их на
экране именно так, и перевод слова сбивал бы его с толку. Пояснения — русские.

Выпекать: `python3 scripts/mermaid_bake.py ru` → `whv-462-*-ru.svg/.png`.

## 1. Календарь баллотировки (Gantt)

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
    title Work and Holiday 462 (Филиппины) — баллотировка 2026–27
    dateFormat YYYY-MM-DD
    axisFormat %b %y
    todayMarker off
    section Регистрация
    Баллотировка открыта — регистрация в ImmiAccount :2026-12-01, 61d
    Регистрация закрывается — полночь AEST :milestone, 2027-01-31, 0d
    section Отбор
    Первый раунд отбора — 8 февраля 2027 :milestone, 2027-02-08, 0d
    Второй раунд отбора — 22 февраля 2027 :milestone, 2027-02-22, 0d
    Дальнейшие раунды — на усмотрение Home Affairs :2027-02-22, 67d
    Баллотировка закрывается — больше отбора нет :milestone, 2027-04-30, 0d
    section После отбора
    28 дней на подачу — затем сбор AUD 840 :2027-02-08, 28d
    Решение ожидается — обычно около 3 месяцев :2027-03-08, 42d
    Въезд в Австралию — в течение 12 месяцев после выдачи :2027-05-04, 365d
```

## 2. Четыре этапа (flowchart) — герой для верха статьи

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","primaryBorderColor":"#1E6BB8",
"mainBkg":"#E8F0FA","nodeBorder":"#1E6BB8","nodeTextColor":"#0F172A",
"lineColor":"#94A3B8","textColor":"#0F172A","secondaryColor":"#F5F7FA",
"tertiaryColor":"#FFFFFF","fontSize":"15px"
}}}%%
flowchart TD
    Start([Держатель паспорта Филиппин<br/>18–30 лет, первая WHV]):::start
    Register[Регистрация в ImmiAccount<br/>оплата AUD 25]:::action
    Received[Статус: Received<br/>вы в баллотировке]:::state
    Pick{Случайный отбор<br/>8 и 22 февраля 2027}:::decision
    Selected[28 календарных дней на подачу<br/>вы должны быть вне Австралии]:::action
    Outcome[Оценка соответствия<br/>возраст, образование, английский, средства]:::state
    Granted[Виза выдана<br/>решение обычно около 3 месяцев]:::grant
    NotPicked[Остаётесь в баллотировке до 30 апреля 2027<br/>новая попытка в следующем программном году]:::terminal
    Draft[Осталось черновиком<br/>оплаты не было]:::terminal
    NotIn[В баллотировке не участвует]:::terminal

    Start --> Register
    Register -->|оплачено и подано до 31 янв 2027| Received
    Register -->|черновик не оплачен| Draft
    Draft --> NotIn
    Received --> Pick
    Pick -->|отобраны| Selected
    Pick -->|не отобраны| NotPicked
    Selected --> Outcome
    Outcome --> Granted

    classDef start fill:#1A2744,stroke:#1A2744,color:#FFFFFF
    classDef action fill:#E8F0FA,stroke:#1E6BB8,stroke-width:1.5px,color:#0F172A
    classDef state fill:#1E6BB8,stroke:#1A2744,stroke-width:1.5px,color:#FFFFFF
    classDef decision fill:#FFF3DC,stroke:#F0A000,stroke-width:1.5px,color:#0F172A
    classDef grant fill:#1A2744,stroke:#1A2744,color:#FFFFFF
    classDef terminal fill:#F5F7FA,stroke:#94A3B8,color:#475569,stroke-dasharray:4 3
```

## 3. Дерево требований (flowchart) — для раздела требований

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","primaryBorderColor":"#1E6BB8",
"mainBkg":"#E8F0FA","nodeBorder":"#1E6BB8","nodeTextColor":"#0F172A",
"lineColor":"#94A3B8","textColor":"#0F172A","secondaryColor":"#F5F7FA",
"tertiaryColor":"#FFFFFF","fontSize":"15px"
}}}%%
flowchart TD
    Age{18–30 лет<br/>на момент регистрации и подачи}:::decision
    TooOld[Подать нельзя]:::terminal
    Edu{Образование}:::decision
    EduOk[Диплом, сертификат, или 2 года<br/>вузовского обучения]:::state
    EduNo[Средняя школа или Certificate I–IV<br/>не подходят]:::terminal
    Eng{Functional English}:::decision
    EngTest[Тест за последние 12 месяцев<br/>IELTS 4,5 · PTE 24 · TOEFL 26]:::state
    EngNo[Просроченный тест или тест<br/>онлайн и дома не подходят]:::terminal
    Funds{Средства}:::decision
    FundsOk[Около AUD 5 000<br/>плюс обратный билет]:::state
    FundsNo[Подать нельзя]:::terminal
    Lodge[Подача в течение 28 календарных дней<br/>только вне Австралии]:::action

    Age -->|нет| TooOld
    Age -->|да| Edu
    Edu -->|есть| EduOk
    Edu -->|нет| EduNo
    EduOk --> Eng
    Eng -->|есть| EngTest
    Eng -->|нет| EngNo
    EngTest --> Funds
    Funds -->|есть| FundsOk
    Funds -->|нет| FundsNo
    FundsOk --> Lodge

    classDef action fill:#E8F0FA,stroke:#1E6BB8,stroke-width:1.5px,color:#0F172A
    classDef state fill:#1E6BB8,stroke:#1A2744,stroke-width:1.5px,color:#FFFFFF
    classDef decision fill:#FFF3DC,stroke:#F0A000,stroke-width:1.5px,color:#0F172A
    classDef terminal fill:#F5F7FA,stroke:#94A3B8,color:#475569,stroke-dasharray:4 3
```

## 4. Статусы регистрации (state diagram) — для «Проверьте статус»

```mermaid
%%{init: {"theme":"base","fontFamily":"Helvetica, Arial, sans-serif","themeVariables":{
"primaryColor":"#E8F0FA","primaryTextColor":"#0F172A","primaryBorderColor":"#1E6BB8",
"mainBkg":"#E8F0FA","nodeBorder":"#1E6BB8","nodeTextColor":"#0F172A",
"lineColor":"#94A3B8","textColor":"#0F172A","edgeLabelBackground":"#FFFFFF",
"secondaryColor":"#F5F7FA","tertiaryColor":"#FFFFFF","titleColor":"#1A2744","fontSize":"15px"
}}}%%
stateDiagram-v2
    direction TB
    [*] --> Draft : начать регистрацию
    Draft --> Received : оплатить AUD 25 и подать
    Draft --> [*] : так и не попал в баллотировку
    Received --> Selected : отобрали в раунде
    Received --> Expired : баллотировка закрылась, 31 год или отзыв
    Selected --> Lodged : подать в течение 28 дней
    Selected --> Expired : 28 дней прошли без подачи
    Lodged --> Granted : решение Home Affairs
    Lodged --> Refused : требования не выполнены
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
