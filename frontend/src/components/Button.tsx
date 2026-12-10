import type { ButtonHTMLAttributes } from "react";
import styles from "./Button.module.css";

export type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
export type ButtonSize = "medium" | "small";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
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

// Link externo com o visual Secondary; o texto leva dois espaços antes da seta, como no Figma.
export function ExternalLinkButton({ href, children, size = "medium" }: { href: string; children: string; size?: ButtonSize }) {
  return (
    <a
      className={`${styles.button} ${styles.link}`}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      data-variant="secondary"
      data-size={size}
    >
      {`${children}  ↗`}
    </a>
  );
}
