(async function () {
  // ---------- Configuration ----------
  const languages = ["en", "zh", "ko", "ja", "asia", "all"]; // English, Chinese, Korean, Japanese + merged Asia
  const langLabels = {
    en: "🇬🇧English",
    zh: "🇨🇳Chinese",
    ko: "🇰🇷Korean",
    ja: "🇯🇵Japanese",
    asia: "🌏 Asian (zh/ko/ja)",
    all: "🌐 All languages"
  };
  const DATA_URL = './Mukbang Dataset Final MatchedNews.csv'; // put your own dataset at the project root (optional)

  // ---------- Controls ----------
  const $transparency = document.getElementById('transparency');
  const $uniform = document.getElementById('uniform');
  const $wNum = document.getElementById('wNum');   // 只保留数字输入
  const $hNum = document.getElementById('hNum');
  const $grid = document.getElementById('grid');
  const $downloadAll = document.getElementById('download-all');

  function selectedSentiments() {
    return Array.from(document.querySelectorAll('.sentFilter'))
      .filter(cb => cb.checked).map(cb => cb.value);
  }

  // 重绘触发
  $transparency.addEventListener('change', render);
  $uniform.addEventListener('change', render);
  document.querySelectorAll('.sentFilter').forEach(cb => cb.addEventListener('change', render));

  // 仅数字输入触发（输入时和回车/失焦时都重绘一次）
  function clamp(val, min, max) {
    val = Number(val);
    if (!Number.isFinite(val)) return min;
    return Math.max(min, Math.min(max, val));
  }
  function setWidth(val) {
    const v = clamp(val, Number($wNum.min), Number($wNum.max));
    if (String(v) !== String($wNum.value)) $wNum.value = v;
    render();
  }
  function setHeight(val) {
    const v = clamp(val, Number($hNum.min), Number($hNum.max));
    if (String(v) !== String($hNum.value)) $hNum.value = v;
    render();
  }
  $wNum.addEventListener('input', () => setWidth($wNum.value));
  $wNum.addEventListener('change', () => setWidth($wNum.value));
  $hNum.addEventListener('input', () => setHeight($hNum.value));
  $hNum.addEventListener('change', () => setHeight($hNum.value));

  // ---------- Data Loading ----------
  let mukbang_vader_result = [];
  try {
    const res = await fetch(DATA_URL);
    if (!res.ok) throw new Error('Fetch failed');
    let text = await res.text();

    // 去除 UTF-8 BOM
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);

    const rows = d3.csvParse(text);

    mukbang_vader_result = rows.map((r) => {
      // Published 在你的表里是"日期字符串"，只要非空就当已发布
      const Published = !!clean(r.Published);

      const Lang = normalizeLang(r.Lang);
      const Sentiment = normalizeSentiment(r.Sentiment); // 输出: Positive/Neutral/Negative

      return {
        // 保留原始字段（可选）
        Year: clean(r.Year),
        Title: clean(r.Title),
        Link: clean(r.Link),
        Source: clean(r.Source),
        Fetched_At: clean(r.Fetched_At),
        Title_en: clean(r.Title_en),
        Compound: toNum(r.Compound),

        // 可视化所需字段
        Published,
        Lang,
        Sentiment,
        Tag1: clean(r.Tag1),
        Tag2: clean(r.Tag2),
        Tag3: clean(r.Tag3),
        Tag4: clean(r.Tag4)
      };
    })
      // 仅保留：语言在四选里、且 Published 非空
      .filter(d => d.Published && ['en', 'zh', 'ko', 'ja'].includes(d.Lang));

  } catch (e) {
    console.warn('CSV 加载失败，使用 demo 数据。', e);
    mukbang_vader_result = demoData();
  }

  // ---------- 工具函数 ----------
  function clean(v) {
    return v == null ? '' : String(v).trim();
  }
  function toNum(v) {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  function normalizeLang(v) {
    const s = clean(v).toLowerCase();
    if (['en', 'eng', 'english'].includes(s)) return 'en';
    if (['zh', 'cn', 'chi', 'chinese'].includes(s)) return 'zh';
    if (['ko', 'kor', 'korean'].includes(s)) return 'ko';
    if (['ja', 'jp', 'jpn', 'japanese'].includes(s)) return 'ja';
    return s || ''; // 其余保持原样（便于过滤时被排除）
  }
  function normalizeSentiment(v) {
    const s = clean(v).toLowerCase();
    if (s.startsWith('pos')) return 'Positive';
    if (s.startsWith('neu')) return 'Neutral';
    if (s.startsWith('neg')) return 'Negative';
    // 不识别的情感统一为 Neutral，避免被过滤掉
    return 'Neutral';
  }

  // ---------- 严格映射表与配色 ----------
  // Tag 严格映射表（全部用小写键，便于大小写不敏感匹配）
  const TAG_TO_DIMENSION = {
    // Policy & Regulation
    "government & platform policy": "Policy & Regulation",
    "public health advocacy": "Policy & Regulation",
    "labour & industry standards": "Policy & Regulation",
    "copyright & intellectual property": "Policy & Regulation",
    "economic & taxation issues": "Policy & Regulation",

    // Entertainment & Celebrity
    "celebrity participation": "Entertainment & Celebrity",
    "brand promotion & commercial endorsement": "Entertainment & Celebrity",
    "fanbase interaction & culture": "Entertainment & Celebrity",

    // Platform & Commercial
    "food performance/contest": "Platform & Commercial",
    "scandal & controversy": "Platform & Commercial",
    "platform growth & algorithm": "Platform & Commercial",
    "sponsorship & partnership": "Platform & Commercial",
    "viral trends & challenges": "Platform & Commercial",
    "monetization model": "Platform & Commercial",

    // Audience Psychology
    "viewing motivation": "Audience Psychology",
    "social connection": "Audience Psychology",
    "emotional comfort (food/viewing)": "Audience Psychology",
    "asmr/sensory experience": "Audience Psychology",
    "parasocial engagement": "Audience Psychology",
    "body image & self-perception": "Audience Psychology",

    // Health & Fitness
    "obesity & weight issues": "Health & Fitness",
    "health risk awareness": "Health & Fitness",
    "dietary trends & habits": "Health & Fitness",
    "mental health & addiction": "Health & Fitness",
    "physical challenge": "Health & Fitness",
  };

  // 每个 Dimension 的主色（可按需调整）
  const DIMENSION_COLORS = {
    "Policy & Regulation": "#1A49FF",
    "Entertainment & Celebrity": "#E377C2",
    "Platform & Commercial": "#F3C11B",
    "Audience Psychology": "#00B767",
    "Health & Fitness": "#E24103",
    "Other": "#6B7280"
  };

  // ---------- Render ----------
  render();

  // 批量下载按钮（如果页面里有这个按钮）
  if ($downloadAll) {
    $downloadAll.addEventListener('click', () => {
      document.querySelectorAll('.card[data-lang] .canvas svg').forEach(svg => {
        const lang = svg.closest('.card')?.dataset?.lang || 'lang';
        downloadSVG(svg, `treemap_${lang}.svg`);
      });
    });
  }

  function render() {
    console.log(
      "Audience Psychology 新闻：",
      mukbang_vader_result
        .filter(d => {
          const tags = [d.Tag1, d.Tag2, d.Tag3, d.Tag4].filter(Boolean);
          return tags.some(t => TAG_TO_DIMENSION[t.toLowerCase()] === "Audience Psychology");
        })
        .map(d => ({
          title: d.Title_en || d.Title,
          url: d.Link
        }))
    );//打印

    const width = Number($wNum.value);   // 从数字输入读取
    const height = Number($hNum.value);

    const sentimentLightness = $uniform.checked
      ? { Positive: 1.0, Neutral: 1.0, Negative: 1.0 }
      : { Positive: 1.4, Neutral: 1, Negative: 0.6 };

    const t = $transparency.value;
    const sentimentOpacity = (t === 'All')
      ? { positiveOpacity: 1, neutralOpacity: 1, negativeOpacity: 1 }
      : {
        positiveOpacity: (t === 'Positive' || t === 'PositiveNegative') ? 1 : 0.1,
        neutralOpacity: t === 'Neutral' ? 1 : 0.1,
        negativeOpacity: (t === 'Negative' || t === 'PositiveNegative') ? 1 : 0.1
      };

    $grid.innerHTML = '';

    const activeSentiments = new Set(selectedSentiments());

    for (const lang of languages) {
      // 对 "asia" 做合并三语的特殊处理
      const langData = (lang === 'asia')
        ? mukbang_vader_result.filter(d =>
          d.Published &&
          ['zh', 'ko', 'ja'].includes(d.Lang) &&
          activeSentiments.has(d.Sentiment)
        )
        : (lang === 'all')
          ? mukbang_vader_result.filter(d =>
            d.Published &&
            ['en', 'zh', 'ko', 'ja'].includes(d.Lang) &&
            activeSentiments.has(d.Sentiment)
          )
          : mukbang_vader_result.filter(d =>
            d.Published &&
            d.Lang === lang &&
            activeSentiments.has(d.Sentiment)
          );

      const tagHierarchy = buildTagHierarchy(langData, { minCount: 2 });
      const svg = createTreemap(
        tagHierarchy,
        { width, height },
        sentimentLightness,
        sentimentOpacity
      );

      const card = document.createElement('div');
      card.className = 'card';
      card.dataset.lang = lang;
      card.innerHTML = `
        <header>
          <h2>${langLabels[lang] || lang}</h2>
          <div class="toolbar">
            <button class="btn btn-dl">Download SVG</button>
          </div>
        </header>
        <div class="canvas"></div>
      `;
      card.querySelector('.canvas').appendChild(svg);
      card.querySelector('.btn-dl').addEventListener('click', () => downloadSVG(svg, `treemap_${lang}.svg`));
      $grid.appendChild(card);
    }
  }

  // ---------- EXACT port of your Observable functions ----------
  function createTreemap(
    tagHierarchy,
    { width = 960, height = 540 } = {},
    // 情感亮度（由 Uniform 控件传入，0~1）
    { Positive = 0.8, Neutral = 0.65, Negative = 0.35 } = {},
    // 情感透明度（由透明度控件传入）
    { positiveOpacity = 1, neutralOpacity = 1, negativeOpacity = 1 } = {},
    // 可选：全局卡片/子块间距
    { categoryGap = 1, tagGap = 0, childGap = 0 } = {}
  ) {
    // ===== 1) 严格映射到 Dimension 并赋主色 =====
    const enriched = (tagHierarchy.children || []).map(d => {
      const key = (d.name || "").toLowerCase().trim();
      const dimension = TAG_TO_DIMENSION[key] || "Other";
      const color = DIMENSION_COLORS[dimension] || DIMENSION_COLORS["Other"];
      return { ...d, dimension, color };
    });

    const grouped = d3.group(enriched, d => d.dimension);
    const groupedHierarchy = {
      name: "Tags",
      children: Array.from(grouped, ([dimension, values]) => ({
        name: dimension,
        color: values[0].color,
        children: values
      }))
    };

    // ===== 2) 层级与布局 =====
    const root = d3.hierarchy(groupedHierarchy)
      .sum(d => d.value)
      .sort((a, b) => (b.value || 0) - (a.value || 0));

    const treemapLayout = d3.treemap()
      .tile(d3.treemapSquarify)
      .size([width, height])
      .paddingTop(d => (d.depth === 1 ? 24 : 0))
      // 分类/标签的外边距
      .paddingRight(d => (d.depth === 1 ? categoryGap / 2 : (d.depth === 2 ? tagGap / 2 : 0)))
      .paddingBottom(d => (d.depth === 1 ? categoryGap / 2 : (d.depth === 2 ? tagGap / 2 : 0)))
      .paddingLeft(d => (d.depth === 1 ? categoryGap / 2 : (d.depth === 2 ? tagGap / 2 : 0)))
      // depth=1 内部是 depth=2（tag）间距；depth=2 内部是 depth=3 间距
      .paddingInner(d => (d.depth === 1 ? tagGap : (d.depth === 2 ? childGap : 0)))
      .round(true);

    treemapLayout(root);

    // ===== 3) 颜色与透明度映射 =====
    const lightnessScale = d3.scaleOrdinal()
      .domain(["positive", "neutral", "negative"])
      .range([Positive, Neutral, Negative]);

    function adjustColor(baseColor, sentiment) {
      const base = d3.lab(baseColor);
      const f = lightnessScale(sentiment) ?? 1.0; // 从比例表取出 (默认 1)

      // 用相对因子调整亮度，而不是覆盖绝对值
      let newL = base.l * f;

      // 合理钳制
      newL = Math.max(25, Math.min(90, newL));

      return d3.lab(newL, base.a, base.b).formatRgb();
    }

    const opacityMap = {
      positive: positiveOpacity,
      neutral: neutralOpacity,
      negative: negativeOpacity
    };

    // ===== 4) SVG =====
    const svg = d3.create("svg")
      .attr("viewBox", [0, 0, width, height])
      .attr("width", width)
      .attr("height", height)
      .attr("style", "max-width:100%;height:auto;font:10px sans-serif;");

    const defs = svg.append("defs");

    // ===== 5) 圆角函数（更自然：与尺寸/间距联动）=====
    const MIN_R = 2;
    const MAX_R = 12;
    const rScale = d3.scaleSqrt()
      .domain([0, 80])
      .range([0, MAX_R]);

    function cornerRadius(d, tagGap = 6) {
      const w = d.x1 - d.x0, h = d.y1 - d.y0;
      const s = Math.min(w, h);
      let r = Math.max(MIN_R, rScale(s));
      r = Math.min(r, s * 0.5);
      r = Math.min(r, tagGap * 1.2);
      return r;
    }

    // ===== 6) depth=1：大类框 + 标题 =====
    const nodesD1 = root.descendants().filter(d => d.depth === 1);
    const g1 = svg.selectAll("g.d1")
      .data(nodesD1)
      .join("g")
      .attr("class", "d1")
      .attr("transform", d => `translate(${d.x0},${d.y0})`);

    g1.append("rect")
      .attr("width", d => d.x1 - d.x0)
      .attr("height", d => d.y1 - d.y0)
      .attr("fill", "#ffffffff")
      .attr("stroke-width", 2);

    g1.append("text")
      .attr("x", 6)
      .attr("y", 18)
      .attr("font-size", 18)
      .attr("font-family", "'PPRightGrotesk-WideBold', sans-serif")
      .attr("font-weight", 800)
      .attr("fill", d => d.data.color)
      .text(d => d.data.name);

    // ===== 7) depth=2：圆角卡片 + 内部 inset + depth=3 子块 =====
    const nodesD2 = root.descendants().filter(d => d.depth === 2);
    const g2 = svg.selectAll("g.d2")
      .data(nodesD2)
      .join("g")
      .attr("class", "d2")
      .attr("transform", d => `translate(${d.x0},${d.y0})`);

    g2.each(function (d, i) {
      const group = d3.select(this);
      const w = d.x1 - d.x0, h = d.y1 - d.y0;
      const rOuter = cornerRadius(d);

      // 1) 外层圆角卡片
      group.append("rect")
        .attr("width", w)
        .attr("height", h)
        .attr("rx", rOuter)
        .attr("ry", rOuter)
        .attr("fill", "#fff");

      // 2) 内部 inset + 内圆角裁剪
      const inset = Math.min(rOuter * 0.6, Math.max(2, tagGap / 2));
      const rInner = Math.max(0, rOuter - inset);

      const contentClipId = `clip-content-${i}`;
      defs.append("clipPath")
        .attr("id", contentClipId)
        .append("rect")
        .attr("x", 0)
        .attr("y", 0)
        .attr("width", Math.max(0, w - 2 * inset))
        .attr("height", Math.max(0, h - 2 * inset))
        .attr("rx", rInner)
        .attr("ry", rInner);

      // 3) 内容容器（平移到 inset，套 clip）
      const content = group.append("g")
        .attr("transform", `translate(${inset},${inset})`)
        .attr("clip-path", `url(#${contentClipId})`);

      // 4) depth=3 子块
      const x0 = d.x0, y0 = d.y0;
      const children = d.children || [];

      content.selectAll("rect.child")
        .data(children)
        .join("rect")
        .attr("class", "child")
        .attr("x", c => c.x0 - x0)
        .attr("y", c => c.y0 - y0)
        .attr("width", c => Math.max(0, c.x1 - c.x0))
        .attr("height", c => Math.max(0, c.y1 - c.y0))
        .attr("fill", c => adjustColor(d.parent.data.color, (c.data.name || "").toLowerCase()))
        .attr("fill-opacity", c => {
          const s = (c.data.name || "").toLowerCase();
          return opacityMap[s] ?? 1;
        })
        .attr("stroke", "none");

      // 5) Tag 文本（按空格强制换行）
      const innerW = Math.max(0, w - 2 * inset);
      const innerH = Math.max(0, h - 2 * inset);
      const MIN_W = 80, MIN_H = 40;

      if (innerW >= MIN_W && innerH >= MIN_H) {
        const pad = 6;
        const fontSize = 16;
        const lineHeight = fontSize * 1.3;

        const label = content.append("text")
          .attr("x", pad)
          .attr("y", pad + fontSize)
          .attr("font-size", fontSize)
          .attr("font-weight", 400)
          .attr("font-family", "'PPRightGrotesk-Medium', sans-serif")
          .attr("fill", "#fff")
          .attr("pointer-events", "none");

        const raw = d.data.name || "";
        const lines = raw.split(/\s+/).filter(Boolean);

        lines.forEach((txt, idx) => {
          label.append("tspan")
            .attr("x", pad)
            .attr("dy", idx === 0 ? 0 : lineHeight)
            .text(txt);
        });
      }
    });

    // ===== 8) tooltip（给 depth=2 即可）=====
    svg.selectAll("g.d2").append("title").text(d => {
      const path = d.ancestors().reverse().map(a => a.data.name).join(" → ");
      const format = d3.format(",d");
      const rootValue = d.ancestors()[d.ancestors().length - 1].value || 0;
      const pct = rootValue > 0 ? (d.value / rootValue) * 100 : 0;
      const percentFormat = d3.format(".1f");
      return `${path}\n出现次数: ${format(d.value)}\n占比: ${percentFormat(pct)}%`;
    });

    return svg.node();
  }

  // 层级构建逻辑（支持 Tag1~Tag4）
  function buildTagHierarchy(data, { minCount = 2 } = {}) {
    const tagHierarchy = { name: "Tags", children: [] };

    // 建立统计字典
    const tagStats = {};

    for (const d of data) {
      // 从 Tag1~Tag4 中收集非空的标签；若不存在这些字段，回退到 Tag
      const tags = [d.Tag1, d.Tag2, d.Tag3, d.Tag4]
        .filter(Boolean)
        .concat(d.Tag && !d.Tag1 && !d.Tag2 && !d.Tag3 && !d.Tag4 ? [d.Tag] : []);

      const sentiment = d.Sentiment ? String(d.Sentiment).toLowerCase() : "neutral";
      if (tags.length === 0) continue;

      for (const tag of tags) {
        const t = String(tag).trim();
        if (!t) continue;
        if (!tagStats[t]) {
          tagStats[t] = { positive: 0, neutral: 0, negative: 0, total: 0 };
        }
        if (["positive", "neutral", "negative"].includes(sentiment)) {
          tagStats[t][sentiment]++;
        } else {
          tagStats[t].neutral++;
        }
        tagStats[t].total++;
      }
    }

    // 转为 Treemap 可用结构
    for (const [name, stats] of Object.entries(tagStats)) {
      if (stats.total < minCount) continue; // 过滤出现次数过少的 tag

      const children = [
        { name: "positive", value: stats.positive },
        { name: "neutral", value: stats.neutral },
        { name: "negative", value: stats.negative }
      ].filter((d) => d.value > 0); // 只保留有值的情感类型

      if (children.length > 0) {
        tagHierarchy.children.push({ name, children });
      }
    }

    // 维持排序：总量从大到小
    tagHierarchy.children.sort((a, b) => (
      b.children.reduce((s, x) => s + x.value, 0) - a.children.reduce((s, x) => s + x.value, 0)
    ));

    return tagHierarchy;
  }

  function downloadSVG(svgNode, filename = 'treemap.svg') {
    const serializer = new XMLSerializer();
    let source = serializer.serializeToString(svgNode);
    if (!source.match(/^<svg[^>]+xmlns=\"http:\/\/www.w3.org\/2000\/svg\"/)) {
      source = source.replace(/^<svg/, '<svg xmlns="http://www.w3.org/2000/svg"');
    }
    if (!source.match(/^<svg[^>]+xmlns:xlink=\"http:\/\/www.w3.org\/1999\/xlink\"/)) {
      source = source.replace(/^<svg/, '<svg xmlns:xlink="http://www.w3.org/1999/xlink"');
    }
    const blob = new Blob([source], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename; document.body.appendChild(a); a.click();
    a.remove(); URL.revokeObjectURL(url);
  }

  // Demo dataset (only used when data.csv is missing)
  function demoData() {
    const rows = [];
    const tags = [
      'Government & Platform Policy',
      'Public Health Advocacy',
      'Labour & Industry Standards',
      'Celebrity Participation',
      'Brand Promotion & Commercial Endorsement',
      'Fanbase Interaction & Culture',
      'Food Performance/Contest',
      'Scandal & Controversy',
      'Platform Growth & Algorithm',
      'Sponsorship & Partnership',
      'Viral Trends & Challenges',
      'Monetization Model',
      'Viewing Motivation',
      'Social Connection',
      'Emotional Comfort (Food/Viewing)',
      'ASMR/Sensory Experience',
      'Parasocial Engagement',
      'Body Image & Self-perception',
      'Obesity & Weight Issues',
      'Health Risk Awareness',
      'Dietary Trends & Habits',
      'Mental Health & Addiction',
      'Physical Challenge'
    ];
    const sents = ['Positive', 'Neutral', 'Negative'];
    for (const lang of languages) {
      if (lang === 'asia') continue; // demo 按单语造，合并时自动取 zh/ko/ja
      for (const tag of tags) {
        for (const s of sents) {
          const n = Math.floor(Math.random() * 6); // 0..5 occurrences
          for (let i = 0; i < n; i++) rows.push({ Published: true, Lang: lang, Tag: tag, Sentiment: s });
        }
      }
    }
    return rows;
  }

})();