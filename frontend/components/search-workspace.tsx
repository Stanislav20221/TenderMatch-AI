"use client";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { apiRequest, describeApiError, getSpecificationValue } from "@/lib/api";
import { displayUnit } from "@/lib/format";
import { compatibilityPresentation, functionalPresentation } from "@/lib/compatibility-presentation";
import { RequestGeneration, resetSearchForm } from "@/lib/search-form-reset";
import { classificationSourceLabel, classificationValue } from "@/lib/classification-presentation";
import { equipmentCategoryLabels } from "@/lib/equipment-labels";
import {
  categoryFilterStatus,
  INITIAL_SEARCH_CATEGORY,
  isSearchResultCurrent,
  makeMatchRequest,
  makeRequirements,
  matchRequestFingerprint,
  NO_CATEGORY_OPTION_LABEL,
  sensorRangeUnits,
  type CategorySelectionOrigin,
  type RequirementField,
} from "@/lib/search-parameters";
import type {
  CatalogStats,
  EquipmentCategory,
  RequirementOperator,
  RequirementsExtractionResponse,
  ClassificationAnalysisResponse,
  ClassificationMode,
  MatchItem,
  MatchRequest,
  MatchResponse,
} from "@/lib/contracts";
import {
  applyEquipmentSelection,
  applyRequirementDraft,
  canApplyExtractedRequirements,
  equipmentTypeLabel,
  manuallySelectEquipmentCategory,
  requestClassification,
  type ExtractionDraftItem,
  type EquipmentSelectionDraft,
} from "@/lib/requirement-extraction";

type CategoryDefinition = {
  types: { value: string; label: string }[];
  fields: RequirementField[];
};

const categories: Record<EquipmentCategory, CategoryDefinition> = {
  pump: {
    types: [
      { value: "centrifugal", label: "Центробежный" },
      { value: "submersible", label: "Погружной" },
      { value: "drainage", label: "Дренажный" },
      { value: "booster", label: "Повышения давления" },
    ],
    fields: [
      { key: "flow", label: "Расход Q", type: "number", unit: "м³/ч", operator: "gte" },
      { key: "head", label: "Напор H", type: "number", unit: "м", operator: "gte" },
      { key: "voltage", label: "Напряжение", type: "number", unit: "В", operator: "eq" },
      { key: "purpose", label: "Назначение", type: "text", unit: null, operator: "eq" },
      { key: "medium", label: "Рабочая среда", type: "text", unit: null, operator: "eq" },
    ],
  },
  valve: {
    types: [
      { value: "gate", label: "Задвижка" },
      { value: "ball", label: "Шаровой кран" },
      { value: "butterfly", label: "Дисковый затвор" },
      { value: "check", label: "Обратный клапан" },
    ],
    fields: [
      { key: "nominal_diameter", label: "Номинальный диаметр", type: "integer", unit: "мм", operator: "eq" },
      { key: "pressure_class", label: "Класс давления", type: "number", unit: "бар", operator: "gte" },
      { key: "body_material", label: "Материал корпуса", type: "text", unit: null, operator: "eq" },
      { key: "valve_design", label: "Конструкция", type: "text", unit: null, operator: "eq" },
      { key: "connection", label: "Присоединение", type: "text", unit: null, operator: "eq" },
    ],
  },
  flow_meter: {
    types: [
      { value: "electromagnetic", label: "Электромагнитный" },
      { value: "ultrasonic", label: "Ультразвуковой" },
      { value: "vortex", label: "Вихревой" },
      { value: "turbine", label: "Турбинный" },
    ],
    fields: [
      { key: "measuring_range", label: "Диапазон измерения", type: "number", unit: "м³/ч", operator: "gte" },
      { key: "nominal_diameter", label: "Номинальный диаметр", type: "integer", unit: "мм", operator: "eq" },
      { key: "accuracy", label: "Погрешность не более", type: "number", unit: "%", operator: "lte" },
      { key: "medium", label: "Рабочая среда", type: "text", unit: null, operator: "eq" },
      { key: "output_signal", label: "Выходной сигнал", type: "text", unit: null, operator: "eq" },
    ],
  },
  sensor: {
    types: [
      { value: "pressure", label: "Давление" },
      { value: "level", label: "Уровень" },
      { value: "temperature", label: "Температура" },
      { value: "moisture", label: "Влажность" },
    ],
    fields: [
      { key: "range_max", label: "Верхний предел диапазона", type: "number", unit: null, operator: "gte" },
      { key: "range_min", label: "Нижний предел диапазона", type: "number", unit: null, operator: "lte" },
      { key: "measured_parameter", label: "Измеряемая величина", type: "text", unit: null, operator: "eq" },
      { key: "supply_voltage", label: "Напряжение питания", type: "number", unit: "В", operator: "eq" },
      { key: "output_signal", label: "Выходной сигнал", type: "text", unit: null, operator: "eq" },
      { key: "ip_rating", label: "Степень защиты", type: "text", unit: null, operator: "eq" },
    ],
  },
  control_cabinet: {
    types: [
      { value: "pump_control", label: "Управление насосами" },
      { value: "booster_control", label: "Повышение давления" },
      { value: "lift_station", label: "Канализационная станция" },
      { value: "telemetry", label: "Телеметрия" },
    ],
    fields: [
      { key: "rated_voltage", label: "Номинальное напряжение", type: "number", unit: "В", operator: "eq" },
      { key: "rated_current", label: "Номинальный ток", type: "number", unit: "А", operator: "gte" },
      { key: "motor_count", label: "Количество двигателей", type: "integer", unit: "шт.", operator: "gte" },
      { key: "protection_rating", label: "Степень защиты", type: "text", unit: null, operator: "eq" },
      { key: "control_mode", label: "Режим управления", type: "text", unit: null, operator: "eq" },
    ],
  },
};

const fieldNames: Record<string, string> = {
  flow: "Расход Q",
  head: "Напор H",
  voltage: "Напряжение",
  purpose: "Назначение",
  medium: "Рабочая среда",
  nominal_diameter: "Номинальный диаметр",
  pressure_class: "Класс давления",
  body_material: "Материал корпуса",
  valve_design: "Конструкция",
  connection: "Присоединение",
  measuring_range: "Диапазон измерения",
  accuracy: "Точность",
  output_signal: "Выходной сигнал",
  range_min: "Нижний предел диапазона",
  range_max: "Верхний предел диапазона",
  supply_voltage: "Напряжение питания",
  measured_parameter: "Измеряемая величина",
  ip_rating: "Степень защиты",
  rated_voltage: "Номинальное напряжение",
  rated_current: "Номинальный ток",
  motor_count: "Количество двигателей",
  protection_rating: "Степень защиты",
  control_mode: "Режим управления",
};

const operatorLabels: Record<RequirementOperator, string> = {
  eq: "равно",
  gte: "не менее",
  lte: "не более",
  between: "в диапазоне",
};

const emptyCategoryDefinition: CategoryDefinition = { types: [], fields: [] };

type ReviewedExtraction = RequirementsExtractionResponse & {
  classification: ClassificationAnalysisResponse;
};

function ClassificationSummary({ analysis }: { analysis: ClassificationAnalysisResponse }) {
  const sourceLabel = classificationSourceLabel(analysis.source);
  return <section className="classification-summary" aria-label="Результат классификации">
    <div className="classification-summary-heading"><strong>Классификация: {sourceLabel}</strong>{analysis.model && <span>{analysis.model} · {analysis.prompt_version}</span>}</div>
    {analysis.rule_result && <p><b>Правила:</b> {classificationValue(analysis.rule_result.category, analysis.rule_result.equipment_type, analysis.rule_result.out_of_scope, equipmentCategoryLabels, categories)}{analysis.rule_result.needs_review ? " · требуется проверка" : ""}</p>}
    {analysis.llm_result && <p><b>Few-shot LLM:</b> {classificationValue(analysis.llm_result.category, analysis.llm_result.equipment_type, analysis.llm_result.out_of_scope, equipmentCategoryLabels, categories)}{analysis.llm_result.needs_review ? " · требуется проверка" : ""}</p>}
    {analysis.conflicts.length > 0 && <div className="classification-conflicts" role="alert"><strong>Методы расходятся</strong>{analysis.conflicts.map((conflict) => <p key={conflict.field}>{conflict.field === "category" ? "Категория" : "Тип"}: правила — {conflict.rules_value ?? "не определено"}; LLM — {conflict.llm_value ?? "не определено"}.</p>)}</div>}
    {analysis.warnings.map((warning) => <p className="classification-warning" key={warning}>{warning}</p>)}
    {analysis.needs_review && <p className="classification-warning">Проверьте значения и подтвердите их вручную. Технические параметры извлечены отдельно детерминированным парсером.</p>}
  </section>;
}

function FieldIcon() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 7h16M7 4v6M4 17h16m-3-3v6" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" /></svg>;
}

function SearchIcon() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.7" stroke="currentColor" strokeWidth="1.8"/><path d="m16 16 4.2 4.2" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"/></svg>;
}

function ResetIcon() {
  return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4.8 9A7.5 7.5 0 1 1 4 13" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"/><path d="M4.8 4.8V9h4.1" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}

function SearchResultCard({ item }: { item: MatchItem }) {
  const [expanded, setExpanded] = useState(false);
  const compatibility = compatibilityPresentation(item.compatibility_status);
  const functional = functionalPresentation(item.functional_status);
  const functionalChecks = item.functional_checks ?? [];
  const checked = item.matched_requirements.map((key) => fieldNames[key] ?? key);
  const unresolved = item.unknown_requirements.map((key) => fieldNames[key] ?? key);
  const specs = Object.entries(item.equipment.specifications)
    .map(([key, value]) => {
      const spec = getSpecificationValue(value);
      if (!spec) return null;
      const unit = displayUnit(spec.unit);
      return [fieldNames[key] ?? key, `${spec.value}${unit ? ` ${unit}` : ""}`] as const;
    })
    .filter((spec): spec is readonly [string, string] => spec !== null)
    .slice(0, expanded ? 12 : 4);

  return (
    <article className={`result-card${compatibility.cardClass ? ` ${compatibility.cardClass}` : ""}`}>
      <div className="result-card-main">
        <div className="result-identity">
          <span className="result-category-icon"><FieldIcon /></span>
          <div className="result-title-wrap">
            <div className="result-title-line"><h3>{item.equipment.model_name}</h3><span className="sku-pill">{item.equipment.sku}</span></div>
            <p>{item.equipment.vendor} <span className="muted-dot">·</span> {equipmentCategoryLabels[item.equipment.category] ?? item.equipment.category} <span className="muted-dot">·</span> {categories[item.equipment.category]?.types.find((type) => type.value === item.equipment.equipment_type)?.label ?? item.equipment.equipment_type}</p>
          </div>
        </div>
        <div className="similarity-block"><span>Cosine similarity</span><strong>{item.similarity.toFixed(3)}</strong></div>
      </div>
      <div className="result-description">{item.equipment.description}</div>
      <div className="compatibility-row">
        <span className={`compatibility-badge ${compatibility.badgeClass}`}>
          <span className="badge-indicator" />{compatibility.label}
        </span>
        <span className={`functional-badge ${functional.className}`}>{functional.label}</span>
        {checked.length > 0 && <span className="check-summary">Проверено: {checked.join(", ")}</span>}
        {unresolved.length > 0 && <span className="check-summary unknown-summary">Неизвестно: {unresolved.join(", ")}</span>}
      </div>
      {functionalChecks.length > 0 && <div className="functional-checks">
        {functionalChecks.map((check) => <p className={`functional-check functional-check-${check.status}`} key={check.capability}>
          <strong>{check.capability}:</strong> {check.reason}{check.evidence ? ` Данные: ${check.evidence}.` : ""}
        </p>)}
      </div>}
      {item.technical_note && <div className="engineering-note"><strong>Инженерное примечание</strong><span>{item.technical_note}</span></div>}
      <Link className="request-action-link" href={`/request/${item.equipment.id}`}>Сформировать заявку</Link>
      <div className="specs-strip">
        {specs.map(([label, value]) => <div className="spec-chip" key={label}><span>{label}</span><strong>{value}</strong></div>)}
        {Object.keys(item.equipment.specifications).length > 4 && <button className="text-button" type="button" onClick={() => setExpanded((current) => !current)}>{expanded ? "Свернуть" : "Все параметры"}</button>}
      </div>
    </article>
  );
}

export function SearchWorkspace() {
  const [category, setCategory] = useState<EquipmentCategory | null>(INITIAL_SEARCH_CATEGORY);
  const [categoryOrigin, setCategoryOrigin] = useState<CategorySelectionOrigin>("unselected");
  const [categoryManuallySelected, setCategoryManuallySelected] = useState(false);
  const [equipmentType, setEquipmentType] = useState("");
  const [equipmentTypeManuallySelected, setEquipmentTypeManuallySelected] = useState(false);
  const [equipmentTypeOrigin, setEquipmentTypeOrigin] = useState<CategorySelectionOrigin>("unselected");
  const [query, setQuery] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [operators, setOperators] = useState<Record<string, RequirementOperator>>({});
  const [upperValues, setUpperValues] = useState<Record<string, string>>({});
  const [exact, setExact] = useState(false);
  const [classificationMode, setClassificationMode] = useState<ClassificationMode>("rules");
  const [paidConfirmationQuery, setPaidConfirmationQuery] = useState<string | null>(null);
  const paidClassificationConfirmed = paidConfirmationQuery === query;
  const [loading, setLoading] = useState(false);
  const [searchSnapshot, setSearchSnapshot] = useState<{ fingerprint: string; response: MatchResponse } | null>(null);
  const [searchError, setSearchError] = useState<{ title: string; description: string } | null>(null);
  const [stats, setStats] = useState<CatalogStats | null>(null);
  const [statsError, setStatsError] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [extraction, setExtraction] = useState<ReviewedExtraction | null>(null);
  const [extractionDraft, setExtractionDraft] = useState<ExtractionDraftItem[]>([]);
  const [selectionDraft, setSelectionDraft] = useState<EquipmentSelectionDraft>({
    category: null,
    equipmentType: null,
    applyCategory: false,
    applyType: false,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  });
  const [extractionError, setExtractionError] = useState<{ title: string; description: string } | null>(null);
  const [extractionMessage, setExtractionMessage] = useState<string | null>(null);
  const searchRequestGeneration = useRef(new RequestGeneration());
  const classificationRequestGeneration = useRef(new RequestGeneration());
  const categoryDefinition = category ? categories[category] : emptyCategoryDefinition;
  const requirements = useMemo(() => makeRequirements(values, categoryDefinition.fields, category, equipmentType, operators, upperValues), [values, categoryDefinition.fields, category, equipmentType, operators, upperValues]);
  const currentMatchRequest = useMemo<MatchRequest | null>(
    () => makeMatchRequest(query, category, equipmentType, requirements, exact),
    [query, category, equipmentType, requirements, exact],
  );
  const currentRequestFingerprint = currentMatchRequest ? matchRequestFingerprint(currentMatchRequest) : null;
  const result = isSearchResultCurrent(searchSnapshot?.fingerprint ?? null, currentRequestFingerprint)
    ? searchSnapshot?.response ?? null
    : null;
  const reviewItems = result?.review_items ?? [];
  const excludedItems = result?.excluded_items ?? [];

  useEffect(() => {
    let active = true;
    apiRequest<CatalogStats>("/api/catalog/stats")
      .then((data) => { if (active) setStats(data); })
      .catch(() => { if (active) setStatsError(true); });
    return () => { active = false; };
  }, []);

  useEffect(() => () => {
    searchRequestGeneration.current.invalidate();
    classificationRequestGeneration.current.invalidate();
  }, []);

  function resetSearch() {
    resetSearchForm({
      setQuery,
      setCategory,
      setCategoryOrigin,
      setCategoryManuallySelected,
      setEquipmentType,
      setEquipmentTypeManuallySelected,
      setEquipmentTypeOrigin,
      setValues,
      setOperators,
      setUpperValues,
      setExact,
      setClassificationMode,
      setPaidConfirmationQuery,
      setLoading,
      setSearchSnapshot,
      setSearchError,
      setExtracting,
      setExtraction,
      setExtractionDraft,
      setSelectionDraft,
      setExtractionError,
      setExtractionMessage,
    }, () => {
      searchRequestGeneration.current.invalidate();
      classificationRequestGeneration.current.invalidate();
    });
  }

  function changeCategory(next: EquipmentCategory | null) {
    const selection = manuallySelectEquipmentCategory({
      category,
      equipmentType,
      categoryManuallySelected,
      typeManuallySelected: equipmentTypeManuallySelected,
      hasExistingRequirements: false,
      hasTypeDependentRequirements: false,
    }, next);
    setCategory(selection.category);
    setCategoryOrigin("manual");
    setCategoryManuallySelected(selection.categoryManuallySelected);
    setEquipmentType(selection.equipmentType);
    setEquipmentTypeManuallySelected(selection.typeManuallySelected);
    setEquipmentTypeOrigin("unselected");
    setValues({});
    setOperators({});
    setUpperValues({});
    setSearchSnapshot(null);
    setSearchError(null);
    setExtraction(null);
    setExtractionDraft([]);
    setSelectionDraft({ category: null, equipmentType: null, applyCategory: false, applyType: false, replaceCategory: false, replaceType: false, replaceRequirements: false });
    setExtractionMessage(null);
    setExtractionError(null);
  }

  function changeQuery(nextQuery: string) {
    setQuery(nextQuery);
    setPaidConfirmationQuery(null);
    setSearchSnapshot(null);
    setSearchError(null);
    setExtraction(null);
    setExtractionDraft([]);
    setSelectionDraft({ category: null, equipmentType: null, applyCategory: false, applyType: false, replaceCategory: false, replaceType: false, replaceRequirements: false });
    setExtractionMessage(null);
    setExtractionError(null);
    if (categoryOrigin === "classification") {
      setCategory(INITIAL_SEARCH_CATEGORY);
      setCategoryOrigin("unselected");
      setCategoryManuallySelected(false);
      setEquipmentType("");
      setEquipmentTypeManuallySelected(false);
      setEquipmentTypeOrigin("unselected");
      setValues({});
      setOperators({});
      setUpperValues({});
    } else if (equipmentTypeOrigin === "classification") {
      setEquipmentType("");
      setEquipmentTypeManuallySelected(false);
      setEquipmentTypeOrigin("unselected");
      if (category === "sensor") {
        setValues((current) => {
          const next = { ...current };
          delete next.range_min;
          delete next.range_max;
          return next;
        });
        setOperators((current) => {
          const next = { ...current };
          delete next.range_min;
          delete next.range_max;
          return next;
        });
        setUpperValues((current) => {
          const next = { ...current };
          delete next.range_min;
          delete next.range_max;
          return next;
        });
      }
    }
  }

  function changeEquipmentType(next: string) {
    if (category === "sensor" && next !== equipmentType) {
      setValues((current) => {
        const nextValues = { ...current };
        delete nextValues.range_min;
        delete nextValues.range_max;
        return nextValues;
      });
      setOperators((current) => {
        const next = { ...current };
        delete next.range_min;
        delete next.range_max;
        return next;
      });
      setUpperValues((current) => {
        const next = { ...current };
        delete next.range_min;
        delete next.range_max;
        return next;
      });
    }
    setEquipmentType(next);
    setEquipmentTypeManuallySelected(true);
    setEquipmentTypeOrigin("manual");
    setSearchSnapshot(null);
    setSearchError(null);
  }

  function setSearchMode(next: boolean) {
    setExact(next);
    setSearchSnapshot(null);
    setSearchError(null);
  }

  async function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentMatchRequest) return;
    const body = currentMatchRequest;
    const fingerprint = matchRequestFingerprint(body);
    const requestToken = searchRequestGeneration.current.begin();
    setLoading(true);
    setSearchSnapshot(null);
    setSearchError(null);
    try {
      const data = await apiRequest<MatchResponse>("/api/match", {
        method: "POST",
        body: JSON.stringify(body),
      });
      if (!searchRequestGeneration.current.isCurrent(requestToken)) return;
      setSearchSnapshot({ fingerprint, response: data });
    } catch (error) {
      if (!searchRequestGeneration.current.isCurrent(requestToken)) return;
      setSearchError(describeApiError(error));
    } finally {
      if (searchRequestGeneration.current.isCurrent(requestToken)) setLoading(false);
    }
  }

  async function recognizeRequirements() {
    if (!query.trim()) return;
    if (classificationMode !== "rules" && !paidClassificationConfirmed) {
      setExtractionError({ title: "Требуется подтверждение", description: "Выберите подтверждение внешнего платного API-вызова перед запуском классификации." });
      return;
    }
    const requestToken = classificationRequestGeneration.current.begin();
    setExtracting(true);
    setExtractionError(null);
    setExtractionMessage(null);
    try {
      const data = await requestClassification(query, classificationMode, paidClassificationConfirmed);
      if (!classificationRequestGeneration.current.isCurrent(requestToken)) return;
      const technical = data.technical_parameters;
      setExtraction({ ...technical, classification: data });
      setSelectionDraft({
        category: data.category,
        equipmentType: data.equipment_type,
        applyCategory: data.category !== null && !data.ambiguous,
        applyType: data.equipment_type !== null && !data.ambiguous,
        replaceCategory: false,
        replaceType: false,
        replaceRequirements: false,
      });
      setExtractionDraft(technical.requirements.map((item, index) => ({
        id: `${item.field}-${index}`,
        field: item.field,
        type: item.type,
        value: String(item.value),
        upperValue: item.upper_value == null ? "" : String(item.upper_value),
        unit: item.unit,
        sourceUnit: item.source_unit ?? null,
        unitCompatible: item.unit_compatible,
        operator: item.operator ?? "",
        confidence: item.confidence,
        unambiguous: item.unambiguous,
        sourceText: item.source_text,
        clarification: item.clarification,
        selected: item.unambiguous && item.unit_compatible && !values[item.field]?.trim(),
        replaceExisting: false,
      })));
    } catch (error) {
      if (!classificationRequestGeneration.current.isCurrent(requestToken)) return;
      setExtractionError(describeApiError(error));
      setExtraction(null);
      setExtractionDraft([]);
      setSelectionDraft({
        category: null,
        equipmentType: null,
        applyCategory: false,
        applyType: false,
        replaceCategory: false,
        replaceType: false,
        replaceRequirements: false,
      });
    } finally {
      if (classificationRequestGeneration.current.isCurrent(requestToken)) {
        setExtracting(false);
        setPaidConfirmationQuery(null);
      }
    }
  }

  function applyRecognizedRequirements() {
    if (!extraction) return;
    const allowedTypes = Object.fromEntries(
      Object.entries(categories).map(([key, definition]) => [key, definition.types.map((type) => type.value)]),
    ) as Record<EquipmentCategory, string[]>;
    const selection = applyEquipmentSelection(
      {
        category,
        equipmentType,
        categoryManuallySelected,
        typeManuallySelected: equipmentTypeManuallySelected,
        hasExistingRequirements: Object.values(values).some((value) => Boolean(value.trim())),
        hasTypeDependentRequirements: category === "sensor"
          && Boolean(values.range_min?.trim() || values.range_max?.trim()),
      },
      selectionDraft,
      allowedTypes,
      true,
    );
    const categoryChanged = selection.category !== category;
    const sensorTypeChanged = selection.category === "sensor"
      && selection.equipmentType !== equipmentType;
    let nextForm = categoryChanged
      ? { values: {}, operators: {}, upperValues: {} }
      : { values, operators, upperValues };
    if (sensorTypeChanged) {
      const nextValues = { ...nextForm.values };
      const nextOperators = { ...nextForm.operators };
      const nextUpperValues = { ...nextForm.upperValues };
      delete nextValues.range_min;
      delete nextValues.range_max;
      delete nextOperators.range_min;
      delete nextOperators.range_max;
      delete nextUpperValues.range_min;
      delete nextUpperValues.range_max;
      nextForm = { values: nextValues, operators: nextOperators, upperValues: nextUpperValues };
    }
    const sensorRangeRequested = extraction.requirements.some((item) => item.field === "range_min" || item.field === "range_max");
    const requirementsCanApply = canApplyExtractedRequirements(extraction.category, selection.category)
      && !(selection.category === "sensor" && sensorRangeRequested && extraction.equipment_type !== selection.equipmentType);
    const applied = requirementsCanApply
      ? applyRequirementDraft(nextForm, extractionDraft, true)
      : { ...nextForm, appliedFields: [], skippedFields: extractionDraft.filter((item) => item.selected).map((item) => item.field) };

    setCategory(selection.category);
    setEquipmentType(selection.equipmentType);
    setCategoryManuallySelected(selection.categoryManuallySelected);
    setEquipmentTypeManuallySelected(selection.typeManuallySelected);
    if (selection.category !== category && selection.appliedFields.includes("category")) {
      setCategoryOrigin("classification");
    }
    if (selection.equipmentType !== equipmentType && selection.appliedFields.includes("equipment_type")) {
      setEquipmentTypeOrigin("classification");
    } else if (categoryChanged && !selection.equipmentType) {
      setEquipmentTypeOrigin("unselected");
    }
    setValues(applied.values);
    setOperators(applied.operators);
    setUpperValues(applied.upperValues);
    setSearchSnapshot(null);
    setSearchError(null);
    const appliedEquipmentFields = selection.appliedFields.map((field) => field === "category" ? "категория" : "тип");
    const appliedCount = applied.appliedFields.length + appliedEquipmentFields.length;
    const skippedCount = applied.skippedFields.length + selection.skippedFields.length;
    setExtractionMessage(
      appliedCount
        ? `Применено: ${appliedEquipmentFields.length ? `${appliedEquipmentFields.join(" и ")}; ` : ""}${applied.appliedFields.length} технических параметров.${skippedCount ? ` Пропущено: ${skippedCount}; проверьте подтверждение ручных значений и соответствие категории.` : ""}`
        : "Данные не применены. Подтвердите категорию/тип или выберите параметры.",
    );
  }

  function updateDraftItem(id: string, update: Partial<ExtractionDraftItem>) {
    setExtractionDraft((current) => current.map((item) => item.id === id ? { ...item, ...update } : item));
  }

  const proposedCategory = selectionDraft.category;
  const proposedTypeOptions = proposedCategory ? categories[proposedCategory].types : [];
  const categoryChangeRequested = selectionDraft.applyCategory && proposedCategory !== null && proposedCategory !== category;
  const categoryRequirementsNeedConfirmation = categoryChangeRequested && Object.values(values).some((value) => Boolean(value.trim()));
  const sensorRangeNeedsConfirmation = category === "sensor"
    && selectionDraft.applyType
    && selectionDraft.equipmentType !== equipmentType
    && Boolean(values.range_min?.trim() || values.range_max?.trim());
  const typeNeedsManualConfirmation = Boolean(equipmentType && equipmentTypeManuallySelected)
    && ((selectionDraft.applyType && selectionDraft.equipmentType !== equipmentType) || categoryChangeRequested);

  return (
    <div className="page-stack">
      <section className="page-heading search-heading">
        <div><div className="eyebrow"><span className="eyebrow-line" /> ИНЖЕНЕРНЫЙ ПОДБОР</div><h1>Поиск оборудования</h1><p>Сопоставьте потребность с каталогом по тексту и обязательным техническим параметрам.</p></div>
        <div className="catalog-health-card">
          <span className="health-icon"><FieldIcon /></span>
          <div><span>Каталог оборудования</span><strong>{stats ? `${stats.total} позиций` : statsError ? "Статус недоступен" : "Загрузка…"}</strong></div>
          {stats && <span className={stats.with_embeddings > 0 ? "health-pill ready" : "health-pill waiting"}>{stats.with_embeddings}/{stats.total} векторов</span>}
        </div>
      </section>

      <div className="search-layout">
        <section className="panel request-panel">
          <div className="panel-heading"><div className="panel-step">01</div><div><h2>Параметры заявки</h2><p>Опишите потребность и задайте жёсткие ограничения</p></div></div>
          <form onSubmit={submitSearch} onChangeCapture={(event) => {
            if (event.target instanceof HTMLTextAreaElement && event.target.id === "request-text") {
              setPaidConfirmationQuery(null);
            }
          }}>
            <div className="classification-mode-control">
              <label className="form-label" htmlFor="classification-mode">Метод анализа заявки</label>
              <select id="classification-mode" className="form-select" value={classificationMode} disabled={loading || extracting} onChange={(event) => {
                setClassificationMode(event.target.value as ClassificationMode);
                setExtraction(null);
                setExtractionDraft([]);
                setExtractionError(null);
                setExtractionMessage(null);
                setPaidConfirmationQuery(null);
              }}>
                <option value="rules">Правила (без LLM)</option>
                <option value="llm">Few-shot LLM</option>
                <option value="hybrid">Гибридный анализ</option>
              </select>
              {classificationMode !== "rules" && <div className="paid-classification-notice">
                <p>Этот режим отправит текст заявки во внешний OpenAI API и может тарифицироваться. Ключ хранится только на backend.</p>
                <label><input type="checkbox" checked={paidClassificationConfirmed} disabled={loading || extracting} onChange={(event) => setPaidConfirmationQuery(event.target.checked ? query : null)} /> Подтверждаю один внешний платный запрос для этой заявки</label>
              </div>}
            </div>
            <label className="form-label" htmlFor="request-text">Описание потребности <span className="required-mark">*</span></label>
            <textarea id="request-text" className="request-textarea" value={query} onChange={(event) => changeQuery(event.target.value)} placeholder="Например: насос для подачи чистой воды в систему водоснабжения…" maxLength={4000} required rows={4} disabled={loading || extracting} />
            <div className="field-meta"><span>Текст используется для поиска по смыслу</span><span>{query.length}/4000</span></div>
            <button className="secondary-button extract-button" type="button" onClick={recognizeRequirements} disabled={loading || extracting || !query.trim()}>{extracting ? "Распознаём…" : "Распознать параметры"}</button>
            {extractionError && <div className="extraction-error" role="alert"><strong>{extractionError.title}</strong><span>{extractionError.description}</span></div>}
            {extraction && <section className="extraction-panel" aria-live="polite">
              <div className="extraction-heading"><div><span className="extraction-kicker">ПРЕДВАРИТЕЛЬНЫЙ РАЗБОР</span><h3>Проверьте распознанные данные</h3><p>Изменения появятся в форме только после подтверждения кнопкой ниже. Поиск автоматически не запускается.</p></div><span className="extraction-confidence">Локальный парсер</span></div>
              <div className="extraction-selection-grid">
                <div className="extraction-selection-field">
                  <label htmlFor="extracted-category">Категория</label>
                  <select id="extracted-category" className="form-select" value={selectionDraft.category ?? ""} onChange={(event) => {
                    const nextCategory = event.target.value ? event.target.value as EquipmentCategory : null;
                    setSelectionDraft((current) => {
                      const nextType = nextCategory && current.equipmentType && categories[nextCategory].types.some((type) => type.value === current.equipmentType)
                        ? current.equipmentType
                        : null;
                      return { ...current, category: nextCategory, equipmentType: nextType, applyCategory: Boolean(nextCategory), applyType: Boolean(nextType && current.applyType) };
                    });
                  }}>
                    <option value="">Не определена</option>
                    {Object.entries(categories).map(([key]) => <option value={key} key={key}>{equipmentCategoryLabels[key as EquipmentCategory]}</option>)}
                  </select>
                  <label className="extraction-select"><input type="checkbox" checked={selectionDraft.applyCategory} disabled={!selectionDraft.category} onChange={(event) => setSelectionDraft((current) => ({ ...current, applyCategory: event.target.checked }))} /><span>Применить категорию</span></label>
                  {selectionDraft.category && !extraction.category_unambiguous && <small>Категория распознана неоднозначно — проверьте выбор.</small>}
                </div>
                <div className="extraction-selection-field">
                  <label htmlFor="extracted-equipment-type">Тип оборудования</label>
                  <select id="extracted-equipment-type" className="form-select" value={selectionDraft.equipmentType ?? ""} onChange={(event) => setSelectionDraft((current) => ({ ...current, equipmentType: event.target.value || null, applyType: Boolean(event.target.value) }))}>
                    <option value="">Любой тип</option>
                    {proposedTypeOptions.map((type) => <option value={type.value} key={type.value}>{type.label}</option>)}
                  </select>
                  <label className="extraction-select"><input type="checkbox" checked={selectionDraft.applyType} disabled={!selectionDraft.equipmentType} onChange={(event) => setSelectionDraft((current) => ({ ...current, applyType: event.target.checked }))} /><span>Применить тип</span></label>
                  {selectionDraft.equipmentType && !extraction.equipment_type_unambiguous && <small>Тип распознан неоднозначно — проверьте выбор.</small>}
                </div>
              </div>
              {selectionDraft.applyCategory && categoryManuallySelected && selectionDraft.category !== category && <label className="replace-manual extraction-confirmation"><input type="checkbox" checked={selectionDraft.replaceCategory} onChange={(event) => setSelectionDraft((current) => ({ ...current, replaceCategory: event.target.checked }))} /><span>{category ? `Подтверждаю замену вручную выбранной категории «${equipmentCategoryLabels[category]}»` : "Подтверждаю ограничение поиска предложенной категорией"}</span></label>}
              {categoryChangeRequested && proposedCategory !== null && <div className="extraction-warning">Анализатор предлагает категорию «{equipmentCategoryLabels[proposedCategory]}». Она станет фильтром только после подтверждения и нажатия кнопки применения.</div>}
              {categoryRequirementsNeedConfirmation && <label className="replace-manual extraction-confirmation"><input type="checkbox" checked={selectionDraft.replaceRequirements} onChange={(event) => setSelectionDraft((current) => ({ ...current, replaceRequirements: event.target.checked }))} /><span>Подтверждаю очистку параметров текущей категории при смене категории</span></label>}
              {typeNeedsManualConfirmation && category && <label className="replace-manual extraction-confirmation"><input type="checkbox" checked={selectionDraft.replaceType} onChange={(event) => setSelectionDraft((current) => ({ ...current, replaceType: event.target.checked }))} /><span>Подтверждаю замену вручную выбранного типа «{equipmentTypeLabel(equipmentType, categories[category].types)}»</span></label>}
              {sensorRangeNeedsConfirmation && !categoryRequirementsNeedConfirmation && <label className="replace-manual extraction-confirmation"><input type="checkbox" checked={selectionDraft.replaceRequirements} onChange={(event) => setSelectionDraft((current) => ({ ...current, replaceRequirements: event.target.checked }))} /><span>Подтверждаю очистку диапазона датчика, заданного в единицах прежнего типа</span></label>}
              {extraction.category && extraction.category !== (selectionDraft.applyCategory ? selectionDraft.category : category) && <div className="extraction-warning">Технические поля из заявки относятся к категории «{equipmentCategoryLabels[extraction.category] ?? extraction.category}». Выберите и подтвердите эту категорию, чтобы применить их.</div>}
              {selectionDraft.equipmentType && extraction.equipment_type && selectionDraft.equipmentType !== extraction.equipment_type && <div className="extraction-warning">Тип изменён вручную на «{proposedTypeOptions.find((type) => type.value === selectionDraft.equipmentType)?.label ?? selectionDraft.equipmentType}». Технические поля будут применены только если соответствуют выбранному типу.</div>}
              {extraction.requirements.length > 0 ? <div className="extraction-items">{extractionDraft.map((item) => {
                const manualValue = Boolean(values[item.field]?.trim());
                const numeric = item.type !== "text";
                return <article className="extraction-item" key={item.id}>
                  <label className="extraction-select"><input type="checkbox" checked={item.selected} disabled={!item.unitCompatible || (numeric && !item.operator)} onChange={(event) => updateDraftItem(item.id, { selected: event.target.checked })} /><span>Добавить</span></label>
                  <div className="extraction-item-title"><strong>{fieldNames[item.field] ?? item.field}</strong><span>{item.confidence.toLocaleString("ru-RU", { style: "percent", maximumFractionDigits: 0 })}{item.unambiguous ? " · однозначно" : " · проверить"}</span></div>
                  <div className="extraction-edit-grid">
                    <label><span>Значение{item.unit ? `, ${displayUnit(item.unit)}` : ""}</span><input className="form-input" type={numeric ? "number" : "text"} step={item.type === "integer" ? "1" : "any"} value={item.value} onChange={(event) => updateDraftItem(item.id, { value: event.target.value })} /></label>
                    {numeric && <label><span>Условие</span><select className="form-select" value={item.operator} onChange={(event) => updateDraftItem(item.id, { operator: event.target.value as RequirementOperator })}><option value="">Выберите оператор</option><option value="eq">Равно</option><option value="gte">Не менее</option><option value="lte">Не более</option><option value="between">Диапазон</option></select></label>}
                    {numeric && item.operator === "between" && <label><span>Верхняя граница{item.unit ? `, ${displayUnit(item.unit)}` : ""}</span><input className="form-input" type="number" step={item.type === "integer" ? "1" : "any"} value={item.upperValue} onChange={(event) => updateDraftItem(item.id, { upperValue: event.target.value })} /></label>}
                  </div>
                  <p className="extraction-source">Фрагмент: «{item.sourceText}»{item.sourceUnit && item.unit && item.sourceUnit !== item.unit ? ` · нормализовано ${item.sourceUnit} → ${item.unit}` : ""}</p>
                  {item.clarification && <p className="extraction-warning">{item.clarification}</p>}
                  {manualValue && <label className="replace-manual"><input type="checkbox" checked={item.replaceExisting} onChange={(event) => updateDraftItem(item.id, { replaceExisting: event.target.checked, selected: event.target.checked || item.selected })} /><span>Заменить вручную заданное значение «{values[item.field]}»</span></label>}
                  {!item.unitCompatible && <p className="extraction-warning">Единица не подходит к полю; этот результат нельзя применить автоматически.</p>}
                </article>;
              })}</div> : <p className="extraction-empty">Параметры из текста не извлечены. Ничего не будет подставлено автоматически.</p>}
              {extraction.ambiguous_fragments.length > 0 && <div className="extraction-ambiguities"><strong>Требует уточнения</strong>{extraction.ambiguous_fragments.map((fragment, index) => <p key={`${index}-${fragment.text}`}><span>«{fragment.text}»</span> — {fragment.reason}</p>)}</div>}
              {extraction.warnings.map((warning) => <div className="pump-note" key={warning}><span className="note-mark">i</span><span>{warning}</span></div>)}
              {extractionMessage && <p className="extraction-message" role="status">{extractionMessage}</p>}
              {(extraction.requirements.length > 0 || extraction.category !== null || extraction.equipment_type !== null) && <button className="primary-button extraction-apply" type="button" onClick={applyRecognizedRequirements}>Применить выбранные данные</button>}
            </section>}

            <div className="form-grid form-grid-two category-grid">
              <div>
                <label className="form-label" htmlFor="category">Категория</label>
                <select id="category" className="form-select" value={category ?? ""} onChange={(event) => changeCategory(event.target.value ? event.target.value as EquipmentCategory : null)} disabled={loading}>
                  <option value="">{NO_CATEGORY_OPTION_LABEL}</option>
                  {Object.entries(categories).map(([key]) => <option value={key} key={key}>{equipmentCategoryLabels[key as EquipmentCategory]}</option>)}
                </select>
                <small className="category-filter-status" role="status">{categoryFilterStatus(category, categoryOrigin, equipmentCategoryLabels)}</small>
              </div>
              <div>
                <label className="form-label" htmlFor="equipment-type">Тип оборудования</label>
                <select id="equipment-type" className="form-select" value={equipmentType} onChange={(event) => changeEquipmentType(event.target.value)} disabled={loading || category === null}>
                  <option value="">{category ? "Любой тип" : "Сначала выберите категорию"}</option>
                  {categoryDefinition.types.map((type) => <option value={type.value} key={type.value}>{type.label}</option>)}
                </select>
              </div>
            </div>

            <div className="requirements-heading"><div><h3>Обязательные параметры</h3><p>Заполненные условия проверяются до ранжирования.</p></div><span className="field-count">{Object.keys(requirements).length} задано</span></div>
            <div className="form-grid form-grid-two requirements-grid">
              {categoryDefinition.fields.map((field) => {
                const fieldOperator = field.type === "text" ? "eq" : operators[field.key] ?? field.operator;
                const unit = (field.key === "range_max" || field.key === "range_min") && category === "sensor" ? sensorRangeUnits[equipmentType] ?? "—" : field.unit;
                return <div className="requirement-field" key={field.key}>
                <div className="requirement-label-row"><label className="form-label" htmlFor={`spec-${field.key}`}>{field.label}</label>{field.type === "text" ? <span className="operator-label">{operatorLabels.eq}</span> : <select className="operator-selector" aria-label={`Условие для поля ${field.label}`} value={fieldOperator} onChange={(event) => { setOperators((current) => ({ ...current, [field.key]: event.target.value as RequirementOperator })); if (event.target.value !== "between") setUpperValues((current) => { const next = { ...current }; delete next[field.key]; return next; }); setSearchSnapshot(null); setSearchError(null); }} disabled={loading}><option value="eq">Равно</option><option value="gte">Не менее</option><option value="lte">Не более</option><option value="between">Диапазон</option></select>}</div>
                <div className="input-with-unit"><input id={`spec-${field.key}`} className="form-input" type={field.type === "text" ? "text" : "number"} min={field.type !== "text" ? "-1000000000" : undefined} step={field.type === "integer" ? "1" : "any"} inputMode={field.type === "text" ? undefined : "decimal"} disabled={loading || ((field.key === "range_max" || field.key === "range_min") && category === "sensor" && !equipmentType)} value={values[field.key] ?? ""} onChange={(event) => { setValues((current) => ({ ...current, [field.key]: event.target.value })); setSearchSnapshot(null); setSearchError(null); }} placeholder={field.type === "text" ? "Не задано" : "—"} />{unit && <span className="unit-suffix">{unit}</span>}</div>
                {fieldOperator === "between" && <div className="input-with-unit upper-bound-input"><input className="form-input" aria-label={`Верхняя граница ${field.label}`} type="number" min={field.type === "integer" ? "0" : undefined} step={field.type === "integer" ? "1" : "any"} value={upperValues[field.key] ?? ""} onChange={(event) => { setUpperValues((current) => ({ ...current, [field.key]: event.target.value })); setSearchSnapshot(null); setSearchError(null); }} placeholder="Верхняя граница" disabled={loading} />{unit && <span className="unit-suffix">{unit}</span>}</div>}
              </div>;
              })}
            </div>
            {category === "sensor" && !equipmentType && <div className="pump-note"><span className="note-mark">i</span><span>Чтобы задать предел диапазона датчика, выберите его тип: единицы измерения зависят от измеряемой величины.</span></div>}
            {category === "pump" && <div className="pump-note"><span className="note-mark">i</span><span>Q и H проверяются раздельно. Без Q-H кривой рабочая точка насоса не подтверждается.</span></div>}

            <div className="search-mode-row"><div><span className="form-label mode-title">Метод ранжирования</span><p>{exact ? "Точная сортировка всех допустимых кандидатов" : "Быстрый векторный поиск HNSW"}</p></div><div className="mode-switch" role="group" aria-label="Метод ранжирования"><button type="button" className={!exact ? "mode-option selected" : "mode-option"} onClick={() => setSearchMode(false)} disabled={loading} aria-pressed={!exact}>HNSW</button><button type="button" className={exact ? "mode-option selected" : "mode-option"} onClick={() => setSearchMode(true)} disabled={loading} aria-pressed={exact}>Точный</button></div></div>

            <div className="search-actions">
              <button className="primary-button search-button" type="submit" disabled={loading || extracting || !query.trim()}><SearchIcon />{loading ? "Выполняется поиск…" : "Найти оборудование"}<span className="button-arrow">→</span></button>
              <button className="secondary-button reset-button" type="button" onClick={resetSearch} aria-label="Сбросить поисковую форму"><ResetIcon /><span>Сбросить</span></button>
            </div>
            <p className="submit-footnote">Поиск отправляется в FastAPI только после нажатия кнопки.</p>
            {extraction?.classification && <ClassificationSummary analysis={extraction.classification} />}
          </form>
        </section>

        <section className="results-column" aria-live="polite">
          {loading && <div className="panel results-placeholder"><span className="loading-spinner"/><h2>Сопоставляем требования</h2><p>Сначала применяются технические ограничения, затем ранжируются допустимые позиции.</p></div>}
          {searchError && <div className="api-error-card" role="alert"><span className="error-icon">!</span><div><h2>{searchError.title}</h2><p>{searchError.description}</p></div></div>}
          {!loading && !searchError && !result && <div className="panel results-placeholder intro-placeholder"><div className="placeholder-illustration"><span className="placeholder-ring ring-one"/><span className="placeholder-ring ring-two"/><span className="placeholder-center"><SearchIcon /></span><span className="placeholder-node node-one"/><span className="placeholder-node node-two"/><span className="placeholder-node node-three"/></div><div className="placeholder-kicker">ГОТОВ К ПОИСКУ</div><h2>Результаты появятся здесь</h2><p>Укажите потребность и обязательные характеристики. Несовместимые позиции будут отфильтрованы на стороне backend.</p><div className="placeholder-footer"><span><span className="tiny-dot blue"/> Техническая фильтрация</span><span><span className="tiny-dot green"/> Ранжирование по сходству</span></div></div>}
          {!loading && result && <>
            <div className="results-header"><div><div className="eyebrow"><span className="eyebrow-line"/> РЕЗУЛЬТАТ ПОИСКА</div><h2>{result.functional_intent ? "Функционально подтверждённые позиции" : "Подходящие позиции"}</h2><p>{Object.keys(requirements).length ? `${result.count} подтверждённых по параметрам · ${result.embedded_eligible_count} допустимых с embeddings` : `${result.count} позиций · технические ограничения не заданы`}</p></div><span className="result-limit-pill">Top-{result.top_k} · {exact ? "Exact" : "HNSW"}</span></div>
            {result.functional_intent && <div className="functional-intent-note" role="status"><strong>Функция по тексту:</strong> {result.functional_intent.label}. Предложена категория «{equipmentCategoryLabels[result.functional_intent.category] ?? result.functional_intent.category}»; фильтр категории не применялся, поиск проверил все категории.</div>}
            {result.items.length === 0 && <div className="panel empty-results"><div className="empty-icon">⌕</div><h3>{result.functional_intent ? "Подтверждённых функциональных совпадений нет" : Object.keys(requirements).length ? "Подтверждённых совпадений нет" : "Совпадений не найдено"}</h3><p>{result.functional_intent ? "Проверьте варианты из раздела «Требует инженерной проверки» либо уточните обязательные характеристики." : Object.keys(requirements).length ? result.eligible_count === 0 ? "Ни одна позиция не прошла все заданные обязательные параметры." : `Технически допустимых позиций: ${result.eligible_count}, но с embeddings текущей модели доступно ${result.embedded_eligible_count}.` : "Для текущего запроса и выбранной категории позиции с embeddings не найдены."}</p></div>}
            {result.items.length > 0 && <div className="results-list">{result.items.map((item) => <SearchResultCard item={item} key={item.equipment.id}/>)}</div>}
            {reviewItems.length > 0 && <section className="unknown-section"><div className="unknown-heading"><div><span className="unknown-kicker">ТРЕБУЕТ ПРОВЕРКИ</span><h3>Функциональные данные каталога неполны</h3><p>Эти позиции нельзя считать подтверждённо подходящими.</p></div><span className="unknown-count">{reviewItems.length}</span></div><div className="results-list">{reviewItems.map((item) => <SearchResultCard item={item} key={item.equipment.id}/>)}</div></section>}
            {result.unknown_items.length > 0 && <section className="unknown-section"><div className="unknown-heading"><div><span className="unknown-kicker">ТРЕБУЕТ ПРОВЕРКИ</span><h3>Неизвестные обязательные параметры</h3><p>Эти позиции не считаются подтверждённо совместимыми.</p></div><span className="unknown-count">{result.unknown_items.length}</span></div><div className="results-list">{result.unknown_items.map((item) => <SearchResultCard item={item} key={item.equipment.id}/>)}</div></section>}
            {excludedItems.length > 0 && <section className="unknown-section"><div className="unknown-heading"><div><span className="unknown-kicker">ИСКЛЮЧЕНО ПО ФУНКЦИИ</span><h3>Противоречит назначению</h3><p>Показано {excludedItems.length} из {result.excluded_count ?? excludedItems.length} ближайших исключённых позиций с причиной.</p></div><span className="unknown-count">{result.excluded_count ?? excludedItems.length}</span></div><div className="results-list">{excludedItems.map((item) => <SearchResultCard item={item} key={item.equipment.id}/>)}</div></section>}
            <div className="result-method-note"><span className="note-mark">i</span><span>Similarity отражает только семантическую близость. Функциональные и обязательные технические проверки показаны отдельно. Для HNSW используется тот же вектор, что и для Exact; реальные списки могут отличаться из-за приближённого обхода индекса.</span></div>
          </>}
        </section>
      </div>
    </div>
  );
}
