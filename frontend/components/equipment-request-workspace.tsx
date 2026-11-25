"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, apiRequest, describeApiError } from "@/lib/api";
import type { Equipment } from "@/lib/contracts";
import {
  buildEquipmentRequestData,
  getEquipmentRequestErrorMessage,
  validateEquipmentQuantity,
} from "@/lib/equipment-request";

type LoadState = "loading" | "ready" | "not-found" | "error";

function formatDate(date: Date | null): string {
  if (!date) return "—";
  return new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", year: "numeric" }).format(date);
}

type LoadResult =
  | { id: string; state: "ready"; equipment: Equipment }
  | { id: string; state: "not-found" | "error"; message: string };

export function EquipmentRequestWorkspace() {
  const params = useParams<{ id: string }>();
  return <EquipmentRequestContent key={params.id} itemId={params.id} />;
}

function EquipmentRequestContent({ itemId }: { itemId: string }) {
  const numericId = Number(itemId);
  const validId = Number.isSafeInteger(numericId) && numericId > 0;
  const [loadResult, setLoadResult] = useState<LoadResult | null>(null);
  const [formedAt, setFormedAt] = useState<Date | null>(null);
  const [recipientName, setRecipientName] = useState("");
  const [department, setDepartment] = useState("");
  const [quantity, setQuantity] = useState("1");
  const quantityValidation = validateEquipmentQuantity(quantity);

  const currentResult = loadResult?.id === itemId ? loadResult : null;
  const loadState: LoadState = !validId
    ? "not-found"
    : currentResult?.state ?? "loading";
  const equipment = currentResult?.state === "ready" ? currentResult.equipment : null;
  const loadError = !validId
    ? getEquipmentRequestErrorMessage(404)
    : currentResult && currentResult.state !== "ready"
      ? currentResult.message
      : "";
  const request = buildEquipmentRequestData(equipment);

  useEffect(() => {
    const timer = window.setTimeout(() => setFormedAt(new Date()), 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    let active = true;
    if (!validId) return () => { active = false; };

    apiRequest<Equipment>(`/api/equipment/${numericId}`)
      .then((data) => {
        if (!active) return;
        setLoadResult({ id: itemId, state: "ready", equipment: data });
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 404) {
          setLoadResult({ id: itemId, state: "not-found", message: getEquipmentRequestErrorMessage(404) });
        } else {
          setLoadResult({
            id: itemId,
            state: "error",
            message: error instanceof ApiError ? describeApiError(error).description : getEquipmentRequestErrorMessage(null),
          });
        }
      });

    return () => { active = false; };
  }, [itemId, numericId, validId]);

  function printRequest() {
    if (!quantityValidation.valid) return;
    window.print();
  }

  return <div className="page-stack equipment-request-page">
    <section className="page-heading request-page-heading">
      <div><div className="eyebrow"><span className="eyebrow-line" /> ДОКУМЕНТ НА ВЫДАЧУ</div><h1>Заявка на получение оборудования</h1><p>Предпросмотр формируется из выбранной записи каталога.</p></div>
      {loadState === "ready" && request && <span className="request-sku-tag">{request.sku}</span>}
    </section>

    {loadState === "loading" && <section className="panel request-load-state" role="status"><span className="loading-spinner" />Загружаем позицию каталога…</section>}
    {(loadState === "not-found" || loadState === "error") && <section className="panel request-load-error" role="alert"><strong>{loadState === "not-found" ? "Оборудование не найдено" : "Не удалось открыть заявку"}</strong><p>{loadError}</p><Link className="secondary-button request-back-link" href="/catalog">Назад к каталогу</Link></section>}

    {loadState === "ready" && request && <div className="request-layout">
      <aside className="panel request-controls" aria-label="Параметры заявки">
        <h2>Данные получателя</h2>
        <label htmlFor="recipient-name">ФИО получателя</label>
        <input id="recipient-name" className="form-input" autoComplete="name" value={recipientName} onChange={(event) => setRecipientName(event.target.value)} placeholder="Введите ФИО" />
        <label htmlFor="recipient-department">Подразделение</label>
        <input id="recipient-department" className="form-input" value={department} onChange={(event) => setDepartment(event.target.value)} placeholder="Введите подразделение" />
        <label htmlFor="equipment-quantity">Количество</label>
        <input id="equipment-quantity" className="form-input" type="number" min="1" step="1" inputMode="numeric" value={quantity} aria-invalid={!quantityValidation.valid} aria-describedby={!quantityValidation.valid ? "quantity-error" : undefined} onChange={(event) => setQuantity(event.target.value)} />
        {!quantityValidation.valid && <p className="request-field-error" id="quantity-error" role="alert">{quantityValidation.error}</p>}
        <button className="primary-button request-print-button" type="button" onClick={printRequest} disabled={!quantityValidation.valid}>Печать</button>
        <Link className="secondary-button request-back-link" href="/catalog">Назад</Link>
        <p className="request-controls-note">В окне печати можно выбрать принтер или сохранить документ в PDF.</p>
      </aside>

      <article className="equipment-request-document" aria-label="Предварительный просмотр заявки">
        <header className="request-document-header">
          <div><span className="request-document-brand">TenderMatch AI</span><h2>Заявка на получение оборудования</h2></div>
          <div className="request-document-date"><span>Дата формирования</span><strong>{formatDate(formedAt)}</strong></div>
        </header>

        <section className="request-document-section">
          <h3>Оборудование</h3>
          <dl className="request-equipment-fields">
            <div><dt>Наименование</dt><dd>{request.name}</dd></div>
            <div><dt>Артикул SKU</dt><dd className="request-monospace">{request.sku}</dd></div>
            <div><dt>Категория</dt><dd>{request.category}</dd></div>
            <div><dt>Тип оборудования</dt><dd>{request.equipmentType}</dd></div>
          </dl>
        </section>

        <section className="request-document-section">
          <h3>Технические характеристики</h3>
          {request.specifications.length > 0
            ? <table className="request-specification-table"><thead><tr><th>Характеристика</th><th>Значение</th></tr></thead><tbody>{request.specifications.map((specification) => <tr key={specification.key}><th scope="row">{specification.label}</th><td>{specification.value}</td></tr>)}</tbody></table>
            : <p className="request-no-specifications">В каталоге характеристики не указаны.</p>}
        </section>

        <section className="request-document-section request-recipient-section">
          <h3>Получение</h3>
          <dl className="request-equipment-fields">
            <div><dt>Количество</dt><dd>{quantityValidation.valid ? quantityValidation.quantity : "—"}</dd></div>
            <div><dt>ФИО получателя</dt><dd>{recipientName.trim() || <span className="request-blank-field" aria-label="Не заполнено" />}</dd></div>
            <div><dt>Подразделение</dt><dd>{department.trim() || <span className="request-blank-field" aria-label="Не заполнено" />}</dd></div>
          </dl>
        </section>

        <section className="request-signatures" aria-label="Подписи">
          <div><span className="request-signature-line" /><strong>Получатель</strong><small>ФИО и подпись</small></div>
          <div><span className="request-signature-line" /><strong>Сотрудник склада</strong><small>ФИО и подпись</small></div>
        </section>
        <footer className="request-document-footer">Заявка не является бухгалтерской накладной. Формирование документа не изменяет остатки и не резервирует оборудование.</footer>
      </article>
    </div>}
  </div>;
}
