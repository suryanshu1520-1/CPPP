"use client";

import React, { createContext, useContext, useEffect, useSyncExternalStore } from "react";

const LanguageContext = createContext();

const LANGUAGE_EVENT = "app_lang_change";

const subscribeLanguage = (callback) => {
  window.addEventListener("storage", callback);
  window.addEventListener(LANGUAGE_EVENT, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(LANGUAGE_EVENT, callback);
  };
};

const getLanguageSnapshot = () => {
  try {
    return localStorage.getItem("app_lang") || "en";
  } catch {
    return "en";
  }
};

const getServerLanguageSnapshot = () => "en";

export const LanguageProvider = ({ children }) => {
  const language = useSyncExternalStore(
    subscribeLanguage,
    getLanguageSnapshot,
    getServerLanguageSnapshot
  );

  // Sync the 'lang-hi' class on the document body for global font changes
  useEffect(() => {
    if (language === "hi") {
      document.body.classList.add("lang-hi");
    } else {
      document.body.classList.remove("lang-hi");
    }
  }, [language]);

  const toggleLanguage = () => {
    const newLang = language === "en" ? "hi" : "en";
    localStorage.setItem("app_lang", newLang);
    window.dispatchEvent(new Event(LANGUAGE_EVENT));
  };

  return (
    <LanguageContext.Provider value={{ language, toggleLanguage }}>
      {children}
    </LanguageContext.Provider>
  );
};

export const useLanguage = () => useContext(LanguageContext);
