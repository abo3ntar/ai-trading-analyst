# محلل التداول الذكي — AI Trading Analyst

شارت حقيقي + محرك تحليل ICT/SMC بالعربي + مساعد صوتي.

## تشغيل محلي

```bash
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
```

افتح http://localhost:8000

## المعمارية

```
backend/
  main.py            FastAPI: /api/analyze, /api/chat, /api/backtest, /api/paper/*
  data/provider.py   بيانات السوق (Yahoo Finance) + كاش + احتياطي واضح التسمية
  data/symbols.py    الأدوات والفريمات
  engine/
    core.py          شموع + مؤشرات (EMA, RSI, MACD, ATR) بدون مكتبات خارجية
    structure.py     قمم/قيعان، HH/HL/LH/LL، BOS، CHOCH
    zones.py         Order Blocks, Breaker, Mitigation, FVG, IFVG
    liquidity.py     BSL/SSL، قمم وقيعان متساوية، كنس السيولة
    levels.py        PDH/PDL، PWH/PWL، الجلسات، بريميوم/ديسكاونت، OTE
    sr.py            دعم/مقاومة، خطوط اتجاه، مؤشرات
    orchestrator.py  خط الأنابيب الكامل → JSON واحد للشارت والكلام
    narrator.py      الشرح العربي مبني على نفس الـ JSON
    commands.py      فهم أوامر عربي/إنجليزي
  backtest/          اختبار تاريخي + صفقات ورقية (SQLite)
frontend/            واجهة واحدة (Lightweight Charts + Canvas overlay + PWA)
```

## مصدر البيانات

Yahoo Finance chart endpoint — مجاني وبلا مفتاح. غير رسمي، فممكن يعمل rate limit.
الترتيب: بيانات حية → كاش → آخر بيانات محفوظة (متعلّمة بتاريخها) → بيانات تجريبية معلّمة.
الواجهة بتقول دايمًا أي واحدة منهم بتشوفها.

## ما لا يعمل بعد

- الصوت بيعتمد على Web Speech API في المتصفح (Chrome). مش موجود في كل المتصفحات.
- الفوليوم غير متاح على أزواج الفوركس من هذا المصدر، فتحليل الفوليوم متوقف بدل ما يتحسب غلط.
- التداول الورقي محفوظ في SQLite على القرص المؤقت (بيتمسح مع إعادة النشر على الخطة المجانية).
