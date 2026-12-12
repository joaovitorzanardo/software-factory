import type { ComponentProps, Ref } from "react";
import styles from "./Button.module.css";

export type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
export type ButtonSize = "medium" | "small";

type ButtonProps = ComponentProps<"button"> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
};

// Botão base (Figma 120:2222). Os data-* servem aos testes e à página de exemplo.
export function Button({ variant = "secondary", size = "medium", type = "button", className, ...resto }: ButtonProps) {
  return (
    <button
      {...resto}
      type={type}
      className={className ? `${styles.button} ${className}` : styles.button}
      data-variant={variant}
      data-size={size}
    />
  );
}

// Link externo com o visual Secondary (ou Primary/Ghost); o texto leva dois espaços antes da seta, como no Figma (arrow={false} tira a seta).
export function ExternalLinkButton({
  href,
  children,
  size = "medium",
  arrow = true,
  variant = "secondary",
  onClick,
  ref,
}: {
  href: string;
  children: string;
  size?: ButtonSize;
  arrow?: boolean;
  variant?: "primary" | "secondary" | "ghost";
  onClick?: () => void;
  ref?: Ref<HTMLAnchorElement>;
}) {
  return (
    <a
      ref={ref}
      className={`${styles.button} ${styles.link}`}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={onClick}
      data-variant={variant}
      data-size={size}
    >
      {arrow ? `${children}  ↗` : children}
    </a>
  );
}
