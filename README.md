# Оценка на акции (Streamlit)

## Стартиране
```
pip install -r requirements.txt
streamlit run app.py
```
Въвеждаш Yahoo тикер (напр. `NVDA`, `SHL.DE`, `ABG.AX`, `NESN.SW`) и натискаш „Анализирай“.
Параметрите (мултипликатори, WACC и т.н.) са вляво.

## Какво смята
EV/EBITDA, Шилър (груба: среден EPS от наличните години x мултипликатор), PEG, Forward P/E и DCF.
За банки и застрахователи вместо EV/EBITDA и DCF се ползват P/B x ROE и DDM.
Резултатът е ред в колоните на шийта „Оценка по 6 метода“ (цени в USD, потенциал като дроб),
може да се свали като CSV и да се постави в таблицата.

## Запис директно в Google Sheets (по желание)
1. В Google Cloud създай service account и свали JSON ключа.
2. Сподели таблицата с имейла на service account като Editor.
3. Създай `.streamlit/secrets.toml`:
```
[gcp_service_account]
type = "service_account"
project_id = "..."
private_key_id = "..."
private_key = "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"
client_email = "...@....iam.gserviceaccount.com"
client_id = "..."
token_uri = "https://oauth2.googleapis.com/token"
```

## Ограничения
- Yahoo дава само 4-5 години отчети, затова „Шилър“ е груба оценка.
- Данните на Yahoo понякога са непълни или грешни (особено нетен дълг на банки и ADR).
- Бик/мечка/макро и преценката кое е „нормален“ мултипликатор за сектора остават за теб.
- Рисковата скала е правило от прости прагове (нетен дълг/EBITDA, покритие на лихвите,
  ликвидност, бета, ROIC), не кредитен рейтинг.
