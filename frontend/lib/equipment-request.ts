import { getSpecificationValue } from "./api.ts";
import type { Equipment } from "./contracts";

const categoryLabels: Record<Equipment["category"], string> = {
  pump: "Насосы",
  valve: "Арматура",
  flow_meter: "Расходомеры",
  sensor: "Датчики",
  control_cabinet: "Шкафы управления",
};

const equipmentTypeLabels: Record<string, string> = {
  centrifugal: "Центробежный",
  submersible: "Погружной",
  drainage: "Дренажный",
  booster: "Повысительный",
  gate: "Задвижка",
  ball: "Шаровой",
  butterfly: "Дисковый",
  check: "Обратный",
  electromagnetic: "Электромагнитный",
  turbine: "Турбинный",
  ultrasonic: "Ультразвуковой",
  vortex: "Вихревой",
  level: "Уровня",
  moisture: "Влажности",
  pressure: "Давления",
  temperature: "Температуры",
  booster_control: "Шкаф управления повысительными насосами",
  lift_station: "Шкаф управления насосной станцией",
  pump_control: "Шкаф управления насосом",
  telemetry: "Шкаф телеметрии",
};

const specificationLabels: Record<string, string> = {
  flow: "Расход Q",
  head: "Напор H",
  voltage: "Напряжение",
  purpose: "Назначение",
  medium: "Рабочая среда",
  nominal_diameter: "Номинальный диаметр",
  pressure_class: "Класс давления",
  body_material: "Материал корпуса",
  valve_design: "Конструкция клапана",
  connection: "Присоединение",
  measuring_range: "Диапазон измерения",
  accuracy: "Точность",
  measured_parameter: "Измеряемый параметр",
  range_min: "Нижний предел диапазона",
  range_max: "Верхний предел диапазона",
  supply_voltage: "Напряжение питания",
  output_signal: "Выходной сигнал",
  ip_rating: "Степень защиты IP",
  rated_voltage: "Номинальное напряжение",
  rated_current: "Номинальный ток",
  motor_count: "Количество двигателей",
  protection_rating: "Степень защиты",
  control_mode: "Режим управления",
};

const unitLabels: Record<string, string> = {
  "m3/h": "м³/ч",
  m: "м",
  V: "В",
  A: "А",
  bar: "бар",
  mm: "мм",
  units: "шт.",
};

export type EquipmentRequestSpecification = {
  key: string;
  label: string;
  value: string;
};

export type EquipmentRequestData = {
  id: number;
  name: string;
  sku: string;
  category: string;
  equipmentType: string;
  specifications: EquipmentRequestSpecification[];
};

export function buildEquipmentRequestData(equipment: Equipment | null | undefined): EquipmentRequestData | null {
  if (!equipment) return null;

  const specifications = Object.entries(equipment.specifications)
    .map(([key, rawValue]) => {
      const specification = getSpecificationValue(rawValue);
      if (!specification) return null;
      const unit = specification.unit ? unitLabels[specification.unit] ?? specification.unit : null;
      return {
        key,
        label: specificationLabels[key] ?? key,
        value: `${specification.value}${unit ? ` ${unit}` : ""}`,
      };
    })
    .filter((value): value is EquipmentRequestSpecification => value !== null);

  return {
    id: equipment.id,
    name: equipment.model_name,
    sku: equipment.sku,
    category: categoryLabels[equipment.category],
    equipmentType: equipmentTypeLabels[equipment.equipment_type] ?? equipment.equipment_type,
    specifications,
  };
}

export type QuantityValidation =
  | { valid: true; quantity: number; error: null }
  | { valid: false; quantity: null; error: string };

export function validateEquipmentQuantity(value: string | number): QuantityValidation {
  if (typeof value === "string" && value.trim() === "") {
    return { valid: false, quantity: null, error: "Укажите количество оборудования." };
  }

  const quantity = typeof value === "number" ? value : Number(value);
  if (!Number.isSafeInteger(quantity) || quantity < 1) {
    return { valid: false, quantity: null, error: "Количество должно быть целым числом не меньше 1." };
  }

  return { valid: true, quantity, error: null };
}

export function getEquipmentRequestErrorMessage(status: number | null): string {
  if (status === 404) return "Позиция оборудования не найдена в каталоге. Вернитесь к каталогу и выберите актуальную позицию.";
  return "Не удалось загрузить оборудование из каталога. Проверьте соединение с backend и попробуйте снова.";
}
