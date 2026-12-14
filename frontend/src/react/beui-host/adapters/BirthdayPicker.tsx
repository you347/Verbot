/**
 * 注册生日选择器：beUI DateRangePicker 的单日模式。
 *
 * 规则：可选；一旦选择，最晚只能选「今天 - 8 年 - 1 天」，
 * 因此任何可选日期都满足「早于今天且年龄大于 8 岁」。
 */
import {
  DateRangePicker,
  DateRangePickerCalendar,
  DateRangePickerClear,
  DateRangePickerContent,
  DateRangePickerFooter,
  DateRangePickerGrid,
  DateRangePickerHeader,
  DateRangePickerTrigger,
  type DateRange
} from "@beui/components/motion/date-range-picker";
import BeUISurface from "../BeUISurface";

export interface BirthdayPickerProps {
  /** YYYY-MM-DD；空表示未填写 */
  value?: string | null;
  onChange: (value: string | null) => void;
}

function iso(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function birthday_bounds(now = new Date()): { min: string; max: string } {
  // 严格大于 8 岁：最晚可选 = 8 年前的昨天
  const max_date = new Date(now.getFullYear() - 8, now.getMonth(), now.getDate() - 1);
  const min_date = new Date(now.getFullYear() - 120, now.getMonth(), now.getDate());
  return { min: iso(min_date), max: iso(max_date) };
}

const LABELS = {
  label: "选择生日",
  singleLabel: "选择生日",
  singlePlaceholder: "选择生日（可选）",
  singleSummaryLabel: "生日",
  singleSelected: "已选择 {date}",
  singleCleared: "生日已清除",
  singleClearLabel: "清除生日",
  clear: "清除",
  clearLabel: "清除生日",
  selectDate: "选择日期",
  chooseMonth: "选择月份",
  chooseYear: "选择年份",
  previousMonth: "上个月",
  nextMonth: "下个月",
  previousYear: "上一年",
  nextYear: "下一年"
};

export default function BirthdayPicker({ value = null, onChange }: BirthdayPickerProps) {
  const bounds = birthday_bounds();
  const range: DateRange | null = value ? { from: value } : null;

  return (
    <BeUISurface className="h-auto w-full">
      <div data-birthday-picker className="w-full">
        <DateRangePicker
          mode="single"
          value={range}
          onValueChange={(next) => onChange(next?.from ?? null)}
          min={bounds.min}
          max={bounds.max}
          closeOnSelect
          showSummary={false}
          label="选择生日"
          labels={LABELS}
        >
          <DateRangePickerTrigger
            placeholder="选择生日（可选）"
            className="h-11 w-full justify-between rounded-xl px-3 text-sm"
          />
          <DateRangePickerContent>
            <DateRangePickerCalendar className="w-full rounded-none border-0">
              <DateRangePickerHeader />
              <DateRangePickerGrid />
              <DateRangePickerFooter>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] text-muted-foreground">
                    需早于今天且年龄大于 8 岁
                  </span>
                  <DateRangePickerClear />
                </div>
              </DateRangePickerFooter>
            </DateRangePickerCalendar>
          </DateRangePickerContent>
        </DateRangePicker>
      </div>
    </BeUISurface>
  );
}
