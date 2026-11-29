import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

type Props = ComponentProps<"button"> & { variant?: "secondary" | "text" | "icon" | "danger" };

export function Button({ className, variant, type = "button", ...props }: Props) {
  return <button type={type} className={cn("button", variant, className)} {...props} />;
}
