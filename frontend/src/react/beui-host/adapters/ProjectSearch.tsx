/**
 * 项目 / 对话搜索适配器：beUI Combobox。
 *
 * 左侧项目树顶部的一行搜索：输入即过滤，分组展示「项目」「对话」，
 * 键盘上下 + Enter 可选中；选中后由 Vue 侧负责切换项目或跳转会话。
 */
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxInput,
  ComboboxItem,
  ComboboxLabel,
  ComboboxList,
  ComboboxTrigger
} from "@beui/components/motion/combobox";
import BeUISurface from "../BeUISurface";

export interface ProjectSearchOption {
  value: string;
  label: string;
  hint?: string;
}

export interface ProjectSearchGroup {
  label: string;
  options: ProjectSearchOption[];
}

export interface ProjectSearchProps {
  groups: ProjectSearchGroup[];
  on_select: (value: string) => void;
}

export default function ProjectSearch({ groups, on_select }: ProjectSearchProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <Combobox onValueChange={(value) => on_select(value)}>
        <ComboboxTrigger className="h-8 rounded-lg border-vb-border bg-vb-surface-2 px-2.5 text-xs hover:border-vb-border-strong">
          <ComboboxInput
            placeholder="搜索项目或对话"
            aria-label="搜索项目或对话"
            className="text-xs text-vb-text placeholder:text-vb-text-3"
            wrapperClassName="gap-1.5 [&_svg]:size-3.5"
          />
        </ComboboxTrigger>
        <ComboboxContent className="border-vb-border bg-vb-elevated">
          <ComboboxList ariaLabel="项目与对话">
            {groups.map((group) => (
              <ComboboxGroup key={group.label}>
                <ComboboxLabel className="text-vb-text-3">{group.label}</ComboboxLabel>
                {group.options.map((option) => (
                  <ComboboxItem
                    key={option.value}
                    value={option.value}
                    textValue={option.label}
                    keywords={option.hint ? [option.hint] : undefined}
                    className="rounded-lg text-vb-text"
                  >
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate text-xs text-vb-text">{option.label}</span>
                      {option.hint ? (
                        <span className="truncate text-[11px] text-vb-text-3">{option.hint}</span>
                      ) : null}
                    </span>
                  </ComboboxItem>
                ))}
              </ComboboxGroup>
            ))}
            <ComboboxEmpty className="text-vb-text-3">没有匹配的项目或对话</ComboboxEmpty>
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
    </BeUISurface>
  );
}
