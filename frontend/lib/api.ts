export const API_PREFIX = "/api/backend";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function extractDetail(payload: unknown): string {
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((entry) => {
          if (typeof entry === "object" && entry !== null && "msg" in entry) {
            return String((entry as { msg: unknown }).msg);
          }
          return String(entry);
        })
        .join("; ");
    }
  }
  return "Сервис вернул неизвестную ошибку.";
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...init?.headers,
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Не удалось связаться с FastAPI. Проверьте, запущен ли backend.");
  }

  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, extractDetail(payload));
  return payload as T;
}

export function describeApiError(error: unknown): { title: string; description: string } {
  if (!(error instanceof ApiError)) {
    return { title: "Не удалось выполнить запрос", description: "Попробуйте ещё раз позже." };
  }
  if (error.status === 0) {
    return { title: "Backend недоступен", description: error.detail };
  }
  if (error.status === 503) {
    const detail = error.detail.toLowerCase();
    if (detail.includes("embeddings are unavailable")) {
      return {
        title: "В каталоге нет embeddings",
        description: "Поиск не запускался. Администратору нужно подготовить embeddings каталога.",
      };
    }
    if (detail.includes("embedding provider is not configured")) {
      return {
        title: "Провайдер embeddings не настроен",
        description: "Поиск временно недоступен. Обратитесь к администратору системы.",
      };
    }
    return { title: "Сервис временно недоступен", description: error.detail };
  }
  if (error.status === 502) {
    return {
      title: "Сервис векторизации не ответил",
      description: "Backend не смог получить embedding запроса. Повторите попытку позже.",
    };
  }
  if (error.status === 422) {
    return { title: "Проверьте параметры заявки", description: error.detail };
  }
  return { title: `Ошибка API (${error.status})`, description: error.detail };
}

export function getSpecificationValue(value: unknown): TypedSpecView | null {
  if (typeof value !== "object" || value === null || !("value" in value)) return null;
  const spec = value as { value: unknown; type?: unknown; unit?: unknown };
  if (typeof spec.value !== "string" && typeof spec.value !== "number" && typeof spec.value !== "boolean") {
    return null;
  }
  return {
    value: spec.value,
    unit: typeof spec.unit === "string" ? spec.unit : null,
    type: typeof spec.type === "string" ? spec.type : "text",
  };
}

export type TypedSpecView = { value: string | number | boolean; unit: string | null; type: string };
