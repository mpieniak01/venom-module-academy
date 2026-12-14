import assert from "node:assert/strict";
import { afterEach, it } from "node:test";
import { cleanup, renderHook } from "@testing-library/react";
import type { PropsWithChildren } from "react";

import { LanguageProvider } from "@/lib/i18n";
import { LANGUAGE_STORAGE_KEY } from "@/lib/i18n/preferences";
import { useTranslation } from "../lib/i18n";

afterEach(() => {
  cleanup();
  window.localStorage.removeItem(LANGUAGE_STORAGE_KEY);
});

it("uses the Venom language and resolves Academy messages from the module", () => {
  window.localStorage.setItem(LANGUAGE_STORAGE_KEY, "de");
  function Wrapper({ children }: PropsWithChildren) {
    return (
      <LanguageProvider
        initialLanguage="de"
        initialDictionary={{ common: { count: "Elemente ({{count}})" } }}
      >
        {children}
      </LanguageProvider>
    );
  }
  const { result } = renderHook(useTranslation, { wrapper: Wrapper });

  assert.equal(result.current("academy.dashboard.title"), "Modelltraining & Feinabstimmung");
  assert.equal(result.current("academy.training.history", { count: 2 }), "Trainingsverlauf (2)");
  assert.equal(result.current("academy.training.history"), "Trainingsverlauf ({{count}})");
  assert.equal(result.current("academy.missing"), "academy.missing");
  assert.equal(result.current("common.count", { count: 3 }), "Elemente (3)");
});
