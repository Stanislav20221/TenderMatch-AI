"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import { equipmentCategoryLabels } from "@/lib/equipment-labels";
import {
  buildQualityQueryDetails,
  describeQualityApiError,
  formatQualityDecimal,
  formatQualityPercent,
  getMissingReferenceSkus,
  getQualityQueryStatus,
  getTechnicalCandidateRange,
  qualityValuesDiffer,
  toggleExpandedQueryId,
  type QualityMetricValues,
  type QualityMode,
  type QualityQuery,
  type QualityReport,
  type QualityScore,
} from "@/lib/quality-report";

const recallMetrics = [
  { key: "recall@1", label: "Recall@1" },
  { key: "recall@3", label: "Recall@3" },
  { key: "recall@5", label: "Recall@5" },
] as const;

const fieldLabels: Record<string, string> = {
  flow: "Расход Q", head: "Напор H", voltage: "Напряжение", purpose: "Назначение",
  medium: "Рабочая среда", nominal_diameter: "Номинальный диаметр", pressure_class: "Класс давления",
  body_material: "Материал корпуса", valve_design: "Конструкция клапана", connection: "Присоединение",
  measuring_range: "Диапазон измерения", accuracy: "Точность", output_signal: "Выходной сигнал",
  range_min: "Нижний предел", range_max: "Верхний предел", supply_voltage: "Напряжение питания",
  measured_parameter: "Измеряемый параметр", ip_rating: "Степень защиты", rated_voltage: "Номинальное напряжение",
  rated_current: "Номинальный ток", motor_count: "Количество двигателей", protection_rating: "Степень защиты",
  control_mode: "Режим управления",
};

const equipmentTypeLabels: Record<string, string> = {
  centrifugal: "Центробежный", submersible: "Погружной", drainage: "Дренажный", booster: "Повысительный",
  gate: "Задвижка", ball: "Шаровой", butterfly: "Дисковый", check: "Обратный",
  electromagnetic: "Электромагнитный", turbine: "Турбинный", ultrasonic: "Ультразвуковой", vortex: "Вихревой",
  level: "Уровня", moisture: "Влажности", pressure: "Давления", temperature: "Температуры",
  booster_control: "Управления повысительными насосами", lift_station: "Канализационной насосной станции",
  pump_control: "Управления насосом", telemetry: "Телеметрии",
};

const errorLabels: Record<string, string> = {
  gold_sku_missing_exact: "Эталон не найден в Exact Top-5",
  gold_sku_missing_hnsw: "Эталон не найден в HNSW Top-5",
  unlabeled_returned_sku: "Найден SKU вне эталона",
  hnsw_omitted_exact_result: "HNSW пропустил результат Exact",
  hnsw_extra_result: "Выдачи HNSW и Exact различаются",
  unexpected_non_empty_result: "Неожиданная непустая выдача",
  unverified_candidates_for_empty_reference: "Есть непроверенные кандидаты",
};

function metricValue(metrics: QualityMetricValues, key: "recall@1" | "recall@3" | "recall@5" | "mrr", mode: QualityMode): QualityScore {
  if (key === "mrr") return metrics[`${mode}_mrr`];
  return metrics[`${mode}_${key}`];
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "Не указана";
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "long", timeStyle: "short" }).format(date);
}

function equipmentTypeLabel(value: string | null): string {
  if (!value) return "Не указан";
  return equipmentTypeLabels[value] ?? value.replaceAll("_", " ");
}

function MetricPair({ exact, hnsw, metric }: { exact: QualityScore; hnsw: QualityScore; metric: "recall@1" | "recall@3" | "recall@5" | "mrr" }) {
  const format = metric === "mrr" ? formatQualityDecimal : formatQualityPercent;
  return <div className="quality-metric-pair" aria-label={`Exact ${format(exact)}, HNSW ${format(hnsw)}`}>
    <span><b>Exact</b>{format(exact)}</span><span><b>HNSW</b>{format(hnsw)}</span>
  </div>;
}

function RecallChart({ metrics }: { metrics: QualityMetricValues }) {
  const baseline = 127;
  const plotHeight = 92;
  const groupStart = 116;
  const groupWidth = 145;
  const barWidth = 25;
  const valueFor = (key: (typeof recallMetrics)[number]["key"], mode: QualityMode) => metricValue(metrics, key, mode);
  const height = (value: QualityScore) => value === null ? 0 : Math.max(0, Math.min(1, value)) * plotHeight;

  return <section className="panel quality-chart-panel" aria-label="Recall Exact и HNSW">
    <div className="panel-heading"><div className="panel-step">02</div><div><h2>Сравнение алгоритмов</h2><p>Полнота эталонных SKU в верхних результатах</p></div></div>
    <ChartLegend />
    <svg className="quality-recall-chart" viewBox="0 0 570 160" role="img" aria-label="Сравнение Exact и HNSW по Recall@1, Recall@3 и Recall@5, шкала от 0 до 100 процентов">
      {[0, 0.5, 1].map((tick) => {
        const y = baseline - tick * plotHeight;
        return <g key={tick}><line x1="55" y1={y} x2="555" y2={y} className="quality-chart-gridline" /><text x="45" y={y + 4} textAnchor="end" className="quality-chart-tick">{Math.round(tick * 100)}%</text></g>;
      })}
      {recallMetrics.map((entry, index) => {
        const x = groupStart + index * groupWidth;
        const exact = valueFor(entry.key, "exact");
        const hnsw = valueFor(entry.key, "hnsw");
        const exactHeight = height(exact);
        const hnswHeight = height(hnsw);
        return <g key={entry.key}>
          <title>{`${entry.label}: Exact ${formatQualityPercent(exact)}, HNSW ${formatQualityPercent(hnsw)}`}</title>
          {exact !== null && <rect x={x} y={baseline - exactHeight} width={barWidth} height={exactHeight} rx="4" className="quality-bar-exact" />}
          {hnsw !== null && <rect x={x + barWidth + 7} y={baseline - hnswHeight} width={barWidth} height={hnswHeight} rx="4" className="quality-bar-hnsw" />}
          <text x={x + barWidth / 2} y={Math.max(22, baseline - exactHeight - 6)} textAnchor="middle" className="quality-chart-value">{exact === null ? "—" : formatQualityPercent(exact)}</text>
          <text x={x + barWidth + 7 + barWidth / 2} y={Math.max(22, baseline - hnswHeight - 6)} textAnchor="middle" className="quality-chart-value">{hnsw === null ? "—" : formatQualityPercent(hnsw)}</text>
          <text x={x + barWidth + 3} y="151" textAnchor="middle" className="quality-chart-label">{entry.label}</text>
        </g>;
      })}
    </svg>
  </section>;
}

function ChartLegend() {
  return <div className="quality-chart-legend" aria-label="Легенда графика">
    <span><i className="quality-legend-exact" /> Exact</span><span><i className="quality-legend-hnsw" /> HNSW</span>
  </div>;
}

function MrrChart({ metrics }: { metrics: QualityMetricValues }) {
  const exact = metrics.exact_mrr;
  const hnsw = metrics.hnsw_mrr;
  const baseline = 127;
  const plotHeight = 92;
  const height = (value: QualityScore) => value === null ? 0 : Math.max(0, Math.min(1, value)) * plotHeight;
  const barWidth = 42;
  return <section className="panel quality-chart-panel quality-mrr-panel" aria-label="Сравнение MRR Exact и HNSW">
    <div className="panel-heading"><div className="panel-step">03</div><div><h2>MRR</h2><p>Ранг первого эталона · шкала 0–1</p></div></div>
    <ChartLegend />
    <svg className="quality-mrr-chart" viewBox="0 0 290 160" role="img" aria-label={`MRR Exact ${formatQualityDecimal(exact)}, HNSW ${formatQualityDecimal(hnsw)}, шкала от 0 до 1`}>
      {[0, 0.5, 1].map((tick) => {
        const y = baseline - tick * plotHeight;
        return <g key={tick}><line x1="45" y1={y} x2="278" y2={y} className="quality-chart-gridline" /><text x="37" y={y + 4} textAnchor="end" className="quality-chart-tick">{tick.toFixed(1)}</text></g>;
      })}
      {([exact, hnsw] as const).map((value, index) => {
        const x = index === 0 ? 92 : 175;
        const barHeight = height(value);
        return <g key={index}>
          {value !== null && <rect x={x} y={baseline - barHeight} width={barWidth} height={barHeight} rx="4" className={index === 0 ? "quality-bar-exact" : "quality-bar-hnsw"} />}
          <text x={x + barWidth / 2} y={Math.max(22, baseline - barHeight - 6)} textAnchor="middle" className="quality-chart-value">{formatQualityDecimal(value)}</text>
          <text x={x + barWidth / 2} y="151" textAnchor="middle" className="quality-chart-label">{index === 0 ? "Exact" : "HNSW"}</text>
        </g>;
      })}
    </svg>
  </section>;
}

function SkuList({ items, ordered = false }: { items: string[]; ordered?: boolean }) {
  if (items.length === 0) return <span className="quality-muted">Не указаны</span>;
  if (ordered) return <ol className="quality-ranked-skus">{items.map((sku) => <li key={sku}><code>{sku}</code></li>)}</ol>;
  return <span className="quality-sku-list">{items.map((sku) => <code key={sku}>{sku}</code>)}</span>;
}

function requirementText(value: QualityQuery["requirements"][string]): string {
  const operators = { eq: "=", gte: "≥", lte: "≤", between: "диапазон" };
  const number = value.operator === "between" && value.upper_value !== null && value.upper_value !== undefined
    ? `${value.value}–${value.upper_value}`
    : `${operators[value.operator]} ${value.value}`;
  return `${number}${value.unit ? ` ${value.unit}` : ""}`;
}

function QueryDetails({ query }: { query: QualityQuery }) {
  const details = buildQualityQueryDetails(query);
  const missingExact = details.missingExactSkus;
  const missingHnsw = details.missingHnswSkus;
  const hasIssues = details.errors.length > 0 || missingExact.length > 0 || missingHnsw.length > 0;

  return <div className="quality-detail-body">
    <section className="quality-detail-block quality-detail-request">
      <h3>Заявка и классификация</h3>
      <p className="quality-full-query">{details.query}</p>
      <p><strong>Категория:</strong> {details.category ? equipmentCategoryLabels[details.category] : "Не указана"} <span className="quality-detail-separator">·</span> <strong>Тип:</strong> {equipmentTypeLabel(details.equipmentType)}</p>
      <p><strong>Эталонное обоснование:</strong> {query.rationale || "Не указано"}</p>
    </section>

    <section className="quality-detail-block">
      <h3>Технические требования</h3>
      {details.requirements.length === 0
        ? <p className="quality-muted">Обязательные параметры не указаны.</p>
        : <dl className="quality-requirements-list">{details.requirements.map(([field, requirement]) => <div key={field}><dt>{fieldLabels[field] ?? field}</dt><dd>{requirementText(requirement)}</dd></div>)}</dl>}
    </section>

    <section className="quality-detail-block quality-detail-columns">
      <div><h3>Эталонные SKU</h3><SkuList items={details.referenceSkus} /></div>
      <div><h3>Найдено Exact · порядок ранжирования</h3><SkuList items={details.exactSkus} ordered /></div>
      <div><h3>Найдено HNSW · порядок ранжирования</h3><SkuList items={details.hnswSkus} ordered /></div>
    </section>

    <section className="quality-detail-block">
      <h3>Метрики по алгоритму</h3>
      <div className="quality-detail-metrics">
        <span>Метрика</span><strong>Exact</strong><strong>HNSW</strong>
        {(["recall@1", "recall@3", "recall@5"] as const).map((key) => <span key={key}>{key.toUpperCase()}<b>{formatQualityPercent(metricValue(query.metrics, key, "exact"))}</b><b>{formatQualityPercent(metricValue(query.metrics, key, "hnsw"))}</b></span>)}
        <span>MRR<b>{formatQualityDecimal(query.metrics.exact_mrr)}</b><b>{formatQualityDecimal(query.metrics.hnsw_mrr)}</b></span>
      </div>
    </section>

    <section className="quality-detail-block quality-detail-technical">
      <h3>Техническая фильтрация и неизвестные характеристики</h3>
      <p>Допустимых кандидатов после техфильтров: Exact — {query.exact_eligible_count}, HNSW — {query.hnsw_eligible_count}.</p>
      <p>Кандидатов с неизвестными характеристиками: Exact — {query.exact_unknown_candidate_count}, HNSW — {query.hnsw_unknown_candidate_count}.</p>
      <p>Неизвестные SKU: Exact — <SkuList items={details.unknownExactSkus} />; HNSW — <SkuList items={details.unknownHnswSkus} />.</p>
      {(query.exact_unknown_candidate_count > 0 || query.hnsw_unknown_candidate_count > 0 || details.unknownExactSkus.length > 0 || details.unknownHnswSkus.length > 0) && <p className="quality-unknown-note">Сохранённый отчёт отмечает неизвестность для SKU, но не содержит перечень конкретных отсутствующих полей.</p>}
      <div className="quality-missing-detail"><strong>Пропущенные эталонные позиции</strong><span>Exact: <SkuList items={missingExact} /></span><span>HNSW: <SkuList items={missingHnsw} /></span></div>
    </section>

    <section className="quality-detail-block">
      <h3>Ошибки и причины</h3>
      {details.errors.length > 0
        ? <ul className="quality-error-list">{details.errors.map((error, index) => <li key={`${error.code}-${error.sku ?? error.skus ?? index}`}><strong>{errorLabels[error.code] ?? error.code}:</strong> {error.reason}{error.sku ? <> <code>{error.sku}</code></> : null}{error.skus ? <> <code>{error.skus}</code></> : null}</li>)}</ul>
        : <p className="quality-no-errors">В сохранённом отчёте ошибок {hasIssues ? "нет; возможные пропуски указаны выше" : "и пропусков нет"}.</p>}
      {details.errors.length === 0 && (missingExact.length > 0 || missingHnsw.length > 0) && <p className="quality-issue-count">Эталонные SKU, не попавшие в выдачу, перечислены выше.</p>}
      <p className="quality-vector-note">Exact и HNSW использовали один query embedding: {query.exact_hnsw_query_embedding_identical ? "да" : "нет"}.</p>
    </section>
  </div>;
}

function RecallCell({ query, metric }: { query: QualityQuery; metric: (typeof recallMetrics)[number]["key"] }) {
  const exact = metricValue(query.metrics, metric, "exact");
  const hnsw = metricValue(query.metrics, metric, "hnsw");
  if (!qualityValuesDiffer(exact, hnsw)) return <span className="quality-recall-value" aria-label={`${metric}: Exact и HNSW ${formatQualityPercent(exact)}`}>{formatQualityPercent(exact)}</span>;
  return <span className="quality-recall-difference"><span><b>E</b>{formatQualityPercent(exact)}</span><span><b>H</b>{formatQualityPercent(hnsw)}</span></span>;
}

function QueryRow({ query, expanded, onToggle }: { query: QualityQuery; expanded: boolean; onToggle: () => void }) {
  const status = getQualityQueryStatus(query);
  const statusLabels = { different: "Алгоритмы различаются", issues: "Есть замечания", ok: "Без расхождений" };
  const missingCount = Math.max(getMissingReferenceSkus(query, "exact").length, getMissingReferenceSkus(query, "hnsw").length);
  return <>
    <tr className={expanded ? "quality-row-expanded" : undefined}>
      <th scope="row" className="quality-query-id">{query.query_id}</th>
      <td>{query.category ? equipmentCategoryLabels[query.category] : "Не указана"}</td>
      <td className="quality-query-text" title={query.query}>{query.query}</td>
      <td><span className="quality-reference-count">{query.reference_skus.length}</span><SkuList items={query.reference_skus} /></td>
      {recallMetrics.map((metric) => <td key={metric.key}><RecallCell query={query} metric={metric.key} /></td>)}
      <td><span className={`quality-row-status quality-status-${status}`}>{status === "different" && <span aria-hidden="true">!</span>}{statusLabels[status]}{status === "issues" && missingCount > 0 ? ` · ${missingCount} проп.` : ""}</span></td>
      <td><button className="quality-detail-toggle" type="button" aria-expanded={expanded} onClick={onToggle}>{expanded ? "Скрыть" : "Подробнее"}</button></td>
    </tr>
    {expanded && <tr className="quality-details-row"><td colSpan={9}><QueryDetails query={query} /></td></tr>}
  </>;
}

function MetricCard({ label, description, exact, hnsw, metric }: { label: string; description: string; exact: QualityScore; hnsw: QualityScore; metric: "recall@1" | "recall@3" | "recall@5" | "mrr" }) {
  return <article className="panel metric-card quality-metric-card">
    <div className="metric-card-top"><span>{label}</span></div>
    <p>{description}</p>
    <MetricPair exact={exact} hnsw={hnsw} metric={metric} />
  </article>;
}

function EvaluationOverview({ report }: { report: QualityReport }) {
  const eligibleRange = getTechnicalCandidateRange(report.per_query);
  const allPositive = report.positive_query_count === report.query_count;
  const exactEmptyAccuracy = report.mean_metrics.exact_empty_result_accuracy;
  const hnswEmptyAccuracy = report.mean_metrics.hnsw_empty_result_accuracy;
  const emptyAccuracyMeasured = exactEmptyAccuracy !== null || hnswEmptyAccuracy !== null;
  return <section className="quality-context-panel" aria-label="Контекст оценки">
    <div><strong>Синтетический каталог</strong><span>{report.catalog.item_count} позиций</span></div>
    <div><strong>Эталонные запросы</strong><span>{report.positive_query_count} из {report.query_count} с положительными SKU</span></div>
    <div><strong>Кандидаты после техфильтров</strong><span>{eligibleRange ? `${eligibleRange.min}–${eligibleRange.max} на запрос` : "Не указано"}</span></div>
    <p>{allPositive ? `Все ${report.query_count} запросов имеют положительные эталоны.` : `Положительных эталонов: ${report.positive_query_count} из ${report.query_count}.`} Пустая выдача: {emptyAccuracyMeasured ? `Exact ${formatQualityPercent(exactEmptyAccuracy)}, HNSW ${formatQualityPercent(hnswEmptyAccuracy)}` : `empty_result_accuracy не измерена (${report.empty_reference_query_count} запросов без релевантных SKU)`}.</p>
  </section>;
}

export default function QualityWorkspace() {
  const [report, setReport] = useState<QualityReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ title: string; description: string } | null>(null);
  const [expandedIds, setExpandedIds] = useState<string[]>([]);
  const recall345Perfect = report !== null && [
    report.mean_metrics["exact_recall@3"], report.mean_metrics["exact_recall@5"],
    report.mean_metrics["hnsw_recall@3"], report.mean_metrics["hnsw_recall@5"],
  ].every((value) => value === 1);

  useEffect(() => {
    let active = true;
    apiRequest<QualityReport>("/api/quality/latest")
      .then((data) => { if (active) setReport(data); })
      .catch((reason: unknown) => { if (active) setError(describeQualityApiError(reason)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  return <div className="page-stack quality-workspace">
    <section className="page-heading quality-heading">
      <div><div className="eyebrow"><span className="eyebrow-line" /> КОНТРОЛЬ РЕЛЕВАНТНОСТИ</div><h1>Качество поиска</h1><p>Exact и HNSW на одних эталонных запросах и одинаковых query embeddings.</p></div>
      <div className={`quality-state-pill ${report ? "quality-state-ready" : ""}`}><span className="quality-state-dot" />{loading ? "Загрузка отчёта" : report ? "Оценка загружена" : error?.title ?? "Отчёт недоступен"}</div>
    </section>

    {loading && <section className="panel quality-load-state" role="status"><span className="loading-spinner" />Загружаем сохранённый отчёт оценки…</section>}
    {!loading && error && <section className="panel quality-load-error" role="alert"><strong>{error.title}</strong><p>{error.description}</p></section>}
    {!loading && report && <>
      <div className="quality-metadata-row">
        <div><span>Дата оценки</span><strong>{formatDate(report.generated_at)}</strong></div>
        <div><span>Модель</span><strong>{report.embedding.model} · {report.embedding.dimensions} измерений</strong></div>
        <div><span>Запросы</span><strong>{report.query_count} оценено</strong></div>
      </div>

      <EvaluationOverview report={report} />

      <section className="metrics-grid quality-metrics-grid" aria-label="Средние метрики поиска">
        <MetricCard label="Recall@1" description="Доля эталонных SKU на первом месте" exact={report.mean_metrics["exact_recall@1"]} hnsw={report.mean_metrics["hnsw_recall@1"]} metric="recall@1" />
        <MetricCard label="Recall@3" description="Доля эталонных SKU в первых трёх позициях" exact={report.mean_metrics["exact_recall@3"]} hnsw={report.mean_metrics["hnsw_recall@3"]} metric="recall@3" />
        <MetricCard label="Recall@5" description="Доля эталонных SKU в первых пяти позициях" exact={report.mean_metrics["exact_recall@5"]} hnsw={report.mean_metrics["hnsw_recall@5"]} metric="recall@5" />
        <MetricCard label="MRR" description="Обратный ранг первого эталонного результата" exact={report.mean_metrics.exact_mrr} hnsw={report.mean_metrics.hnsw_mrr} metric="mrr" />
        <article className="panel metric-card quality-metric-card"><div className="metric-card-top"><span>Совпадение Top-5</span></div><p>Пересечение выдач HNSW и Exact</p><strong className="quality-large-score">{formatQualityPercent(report.mean_metrics["hnsw_exact_overlap@5"])}</strong></article>
        <article className="panel metric-card quality-metric-card"><div className="metric-card-top"><span>Покрытие embeddings</span></div><p>Каталог, проиндексированный текущей моделью</p><strong className="quality-large-score">{report.catalog.item_count > 0 ? formatQualityPercent(report.catalog.current_model_embedding_count / report.catalog.item_count) : "Не измерено"}</strong><small>{report.catalog.current_model_embedding_count} / {report.catalog.item_count} позиций</small></article>
      </section>

      <div className="quality-chart-grid"><RecallChart metrics={report.mean_metrics} /><MrrChart metrics={report.mean_metrics} /></div>

      <section className="quality-caveat-panel" aria-label="Ограничения интерпретации">
        <strong>Как интерпретировать оценку</strong>
        <p>Каталог синтетический и содержит {report.catalog.item_count} позиций; эталонная разметка предварительная и требует экспертной проверки. Все {report.positive_query_count} запросов имеют положительные эталоны; empty_result_accuracy не измерена ({report.empty_reference_query_count} запросов без релевантных SKU). Для этих запросов технические фильтры оставляют {getTechnicalCandidateRange(report.per_query)?.min}–{getTechnicalCandidateRange(report.per_query)?.max} допустимые позиции. {recall345Perfect ? "Recall@3/5 = 100% на этом наборе" : "Значения Recall отражают только этот набор"} и не означает универсальную точность на реальных тендерах.</p>
        <p>Similarity — мера близости векторов, а не вероятность технического соответствия.</p>
      </section>

      <section className="panel quality-table-panel">
        <div className="panel-heading"><div className="panel-step">04</div><div><h2>Результаты по запросам</h2><p>{report.query_count} запросов · эталоны, полнота и статус алгоритмов</p></div></div>
        <div className="quality-table-scroll">
          <table className="quality-table">
            <thead><tr><th scope="col">ID</th><th scope="col">Категория</th><th scope="col">Текст заявки</th><th scope="col">Эталонные SKU</th><th scope="col">Recall@1</th><th scope="col">Recall@3</th><th scope="col">Recall@5</th><th scope="col">Статус</th><th scope="col">Детали</th></tr></thead>
            <tbody>{report.per_query.map((query) => <QueryRow key={query.query_id} query={query} expanded={expandedIds.includes(query.query_id)} onToggle={() => setExpandedIds((current) => toggleExpandedQueryId(current, query.query_id))} />)}</tbody>
          </table>
        </div>
      </section>
    </>}
  </div>;
}
