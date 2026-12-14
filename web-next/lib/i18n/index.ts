"use client";

import { useCallback } from "react";

import { useLanguage as useVenomLanguage } from "@/lib/i18n";

import { academy as de } from "./locales/academy/de";
import { academy as en } from "./locales/academy/en";
import { academy as pl } from "./locales/academy/pl";

const dictionaries = { de, en, pl };

function academyMessage(locale: Record<string, unknown>, path: string) {
  let value: unknown = locale;
  for (const part of path.split(".")) {
    if (!value || typeof value !== "object" || !Object.hasOwn(value, part)) return undefined;
    value = (value as Record<string, unknown>)[part];
  }
  return typeof value === "string" ? value : undefined;
}

export function useLanguage() {
  const { language, setLanguage, t: translateVenom } = useVenomLanguage();
  const t = useCallback<typeof translateVenom>((key, replacements) => {
    if (!key.startsWith("academy.")) return translateVenom(key, replacements);
    const path = key.slice("academy.".length);
    const message = academyMessage(dictionaries[language], path) ?? academyMessage(pl, path) ?? key;
    if (!replacements) return message;
    return message.replace(/\{\{([^{}]*)\}\}/g, (placeholder, rawKey: string) => {
      const name = rawKey.trim();
      return Object.hasOwn(replacements, name) ? String(replacements[name]) : placeholder;
    });
  }, [language, translateVenom]);

  return { language, setLanguage, t };
}

export function useTranslation() {
  return useLanguage().t;
}
