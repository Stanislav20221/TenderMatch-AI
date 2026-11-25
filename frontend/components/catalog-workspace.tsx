"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { apiRequest, describeApiError, getSpecificationValue } from "@/lib/api";
import { displayUnit } from "@/lib/format";
import type { CatalogStats, Equipment, EquipmentCategory, EquipmentPage } from "@/lib/contracts";

const categoryLabels: Record<EquipmentCategory, string> = {
  pump: "Насосы",
  valve: "Арматура",
  flow_meter: "Расходомеры",
  sensor: "Датчики",
  control_cabinet: "Шкафы управления",
};

const fieldLabels: Record<string, string> = {
  flow: "Расход Q", head: "Напор H", voltage: "Напряжение", purpose: "Назначение", medium: "Рабочая среда",
  nominal_diameter: "Номинальный диаметр", pressure_class: "Класс давления", body_material: "Материал корпуса",
  valve_design: "Конструкция", connection: "Присоединение", measuring_range: "Диапазон измерения", accuracy: "Точность",
  measured_parameter: "Измеряемая величина", range_min: "Нижний предел диапазона", range_max: "Верхний предел диапазона",
  supply_voltage: "Напряжение питания", output_signal: "Выходной сигнал", ip_rating: "Степень защиты",
  rated_voltage: "Номинальное напряжение", rated_current: "Номинальный ток", motor_count: "Количество двигателей",
  protection_rating: "Степень защиты", control_mode: "Режим управления",
};

const PAGE_SIZE = 100;

function Specifications({ equipment }: { equipment: Equipment }) {
  const specs = Object.entries(equipment.specifications)
    .map(([key, raw]) => {
      const spec = getSpecificationValue(raw);
      if (!spec) return null;
      const unit = displayUnit(spec.unit);
      return { key, label: fieldLabels[key] ?? key, value: `${spec.value}${unit ? ` ${unit}` : ""}` };
    })
    .filter((spec): spec is NonNullable<typeof spec> => spec !== null);

  if (!specs.length) return <p className="spec-empty">Технические характеристики не указаны.</p>;
  return <dl className="catalog-spec-grid">{specs.map((spec) => <div key={spec.key}><dt>{spec.label}</dt><dd>{spec.value}</dd></div>)}</dl>;
}

export function CatalogWorkspace() {
  const [category, setCategory] = useState<EquipmentCategory | "">("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<EquipmentPage | null>(null);
  const [stats, setStats] = useState<CatalogStats | null>(null);
  const [statsUnavailable, setStatsUnavailable] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ title: string; description: string } | null>(null);

  useEffect(() => {
    let active = true;
    const search = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (category) search.set("category", category);
    apiRequest<EquipmentPage>(`/api/equipment?${search.toString()}`)
      .then((data) => { if (active) setPage(data); })
      .catch((err: unknown) => { if (active) setError(describeApiError(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [category, offset]);

  useEffect(() => {
    let active = true;
    apiRequest<CatalogStats>("/api/catalog/stats")
      .then((data) => { if (active) setStats(data); })
      .catch(() => { if (active) { setStats(null); setStatsUnavailable(true); } });
    return () => { active = false; };
  }, []);

  const visibleItems = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase("ru");
    if (!page || !normalized) return page?.items ?? [];
    return page.items.filter((item) => [item.sku, item.model_name, item.vendor, item.equipment_type, item.description]
      .some((value) => value.toLocaleLowerCase("ru").includes(normalized)));
  }, [page, query]);

  function changeCategory(value: string) {
    setLoading(true);
    setError(null);
    setCategory(value as EquipmentCategory | "");
    setOffset(0);
  }

  return (
    <div className="page-stack">
      <section className="page-heading catalog-heading">
        <div><div className="eyebrow"><span className="eyebrow-line" /> БАЗА ОБОРУДОВАНИЯ</div><h1>Каталог оборудования</h1><p>Позиции и характеристики, полученные непосредственно из FastAPI.</p></div>
        <div className="catalog-overview"><div><span>Всего позиций</span><strong>{stats?.total ?? (statsUnavailable ? "Недоступно" : "—")}</strong></div><div><span>С embeddings</span><strong>{stats ? `${stats.with_embeddings} / ${stats.total}` : statsUnavailable ? "Недоступно" : "—"}</strong></div><div><span>Категорий</span><strong>{stats ? Object.keys(stats.by_category).length : statsUnavailable ? "Недоступно" : "—"}</strong></div></div>
      </section>

      <section className="panel catalog-panel">
        <div className="catalog-toolbar">
          <label className="search-filter"><span className="filter-search-icon" aria-hidden="true">⌕</span><span className="sr-only">Поиск в загруженной странице каталога</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="SKU, модель, производитель…" /></label>
          <label className="category-filter"><span>Категория</span><select className="form-select" value={category} onChange={(event) => changeCategory(event.target.value)}><option value="">Все категории</option>{Object.entries(categoryLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
        </div>
        <div className="catalog-result-meta"><span>{page ? `Показано ${visibleItems.length} из ${page.items.length} на этой странице · всего ${page.total}` : "Загрузка каталога…"}</span>{page && page.total > PAGE_SIZE && <span>Фильтр по тексту ищет только в загруженной странице.</span>}</div>

        {loading && <div className="catalog-state"><span className="loading-spinner"/><strong>Загружаем каталог</strong><p>Получаем данные и статусы индексации.</p></div>}
        {!loading && error && <div className="api-error-card catalog-error" role="alert"><span className="error-icon">!</span><div><h2>{error.title}</h2><p>{error.description}</p></div></div>}
        {!loading && !error && visibleItems.length === 0 && <div className="catalog-state"><span className="empty-icon">⌕</span><strong>{query ? "Совпадений не найдено" : "Каталог пуст"}</strong><p>{query ? "Измените запрос или фильтр категории." : "Backend пока не вернул позиции оборудования."}</p></div>}
        {!loading && !error && visibleItems.length > 0 && <>
          <div className="catalog-table-wrap"><table className="catalog-table"><thead><tr><th>SKU</th><th>Модель и производитель</th><th>Категория</th><th>Embeddings</th><th>Характеристики</th></tr></thead><tbody>
            {visibleItems.map((item) => <tr key={item.id}><td><span className="sku-pill">{item.sku}</span></td><td><strong className="table-model">{item.model_name}</strong><span className="table-vendor">{item.vendor} · {item.equipment_type}</span></td><td>{categoryLabels[item.category] ?? item.category}</td><td><span className={item.embedding_model ? "index-status indexed" : "index-status not-indexed"}><span className="badge-indicator"/>{item.embedding_model ? "Индексирован" : "Не индексирован"}</span>{item.embedding_model && <span className="index-model">{item.embedding_model}</span>}</td><td><details className="spec-details"><summary>Параметры</summary><div className="spec-details-content"><p className="catalog-description">{item.description}</p><Specifications equipment={item}/></div></details><Link className="request-action-link" href={`/request/${item.id}`}>Сформировать заявку</Link></td></tr>)}
          </tbody></table></div>
          <div className="catalog-mobile-list">{visibleItems.map((item) => <article className="catalog-mobile-card" key={item.id}><div className="mobile-card-top"><span className="sku-pill">{item.sku}</span><span className={item.embedding_model ? "index-status indexed" : "index-status not-indexed"}><span className="badge-indicator"/>{item.embedding_model ? "Индексирован" : "Без embeddings"}</span></div><h3>{item.model_name}</h3><p className="table-vendor">{item.vendor} · {categoryLabels[item.category]} · {item.equipment_type}</p><p className="catalog-description">{item.description}</p><details className="spec-details"><summary>Технические характеристики</summary><Specifications equipment={item}/></details><Link className="request-action-link" href={`/request/${item.id}`}>Сформировать заявку</Link></article>)}</div>
        </>}

        {page && page.total > PAGE_SIZE && <div className="pagination"><button type="button" className="secondary-button" disabled={offset === 0 || loading} onClick={() => { setLoading(true); setError(null); setOffset(Math.max(0, offset - PAGE_SIZE)); }}>← Назад</button><span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.ceil(page.total / PAGE_SIZE)}</span><button type="button" className="secondary-button" disabled={offset + PAGE_SIZE >= page.total || loading} onClick={() => { setLoading(true); setError(null); setOffset(offset + PAGE_SIZE); }}>Далее →</button></div>}
      </section>
      <p className="catalog-footnote"><span className="note-mark">i</span> Статус индексации показан по полю <code>embedding_model</code>, а счётчики — по read-only endpoint статистики каталога.</p>
    </div>
  );
}
