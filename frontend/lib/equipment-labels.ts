import type { EquipmentCategory } from "./contracts";

export const equipmentCategoryLabels: Record<EquipmentCategory, string> = {
  pump: "Насосы",
  valve: "Арматура",
  flow_meter: "Расходомеры",
  sensor: "Датчики",
  control_cabinet: "Шкафы управления",
};
