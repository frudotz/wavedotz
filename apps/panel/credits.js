export const CREDITS = {
  opening: {
    before: "Bu projenin temeli ",
    linkText: "@Yagofor",
    linkUrl: "https://github.com/yagofor",
    after: "'un FL AI Chat ön sürüm çalışmasına dayanır. Desteği için teşekkür ederiz.",
  },
  groups: [
    {
      title: "FL Studio köprüsü (MCP)",
      items: [
        {
          name: "fLMCP / flmcp-studio 2.0.0",
          author: "geezoria",
          license: "MIT",
          url: "https://github.com/geezoria/FLStudioMCP",
          role: "FL Studio ile konuşan köprü betikleri ve istemci",
        },
        {
          name: "loopMIDI",
          author: "Tobias Erichsen",
          license: "",
          url: "https://www.tobias-erichsen.de/software/loopmidi.html",
          role: "Köprüyü uyandıran sanal MIDI portu, ayrı kurulur",
        },
      ],
    },
    {
      title: "Kütüphaneler",
      items: [
        { name: "FastAPI", license: "MIT", url: "https://github.com/fastapi/fastapi", role: "Yerel API" },
        { name: "Starlette", license: "BSD-3-Clause", url: "https://github.com/Kludex/starlette", role: "Web altyapısı" },
        { name: "Uvicorn", license: "BSD-3-Clause", url: "https://github.com/Kludex/uvicorn", role: "Yerel sunucu" },
        { name: "Pydantic", license: "MIT", url: "https://github.com/pydantic/pydantic", role: "Veri doğrulama" },
        { name: "NumPy", license: "BSD-3-Clause", url: "https://github.com/numpy/numpy", role: "Ses ölçümü ve mastering" },
        { name: "SciPy", license: "BSD-3-Clause", url: "https://github.com/scipy/scipy", role: "Ses ölçümü ve mastering" },
        { name: "Mido", license: "MIT", url: "https://github.com/mido/mido", role: "MIDI dosyaları" },
        { name: "PyYAML", license: "MIT", url: "https://pyyaml.org", role: "Ayarlar ve not başlıkları" },
        { name: "SQLite", license: "Kamu malı", url: "https://sqlite.org", role: "Kayıtlar ve arama" },
      ],
    },
    {
      title: "Yapay zeka araçları",
      items: [
        {
          name: "Antigravity (Google), Codex (OpenAI), Claude Code (Anthropic)",
          license: "",
          url: "",
          role: "Öneri üreten modeller; kendi hesabınla çalışır",
        },
      ],
    },
    {
      title: "Geliştirme",
      items: [
        { name: "T3 Code", license: "", url: "https://t3.codes", role: "Ajan orkestrasyonu" },
        { name: "Playwright MCP", license: "", url: "https://github.com/microsoft/playwright-mcp", role: "Panel denemeleri" },
        { name: "pytest", license: "MIT", url: "https://github.com/pytest-dev/pytest", role: "Testler" },
        { name: "HTTPX", license: "BSD-3-Clause", url: "https://github.com/encode/httpx", role: "Testler" },
        { name: "uv", license: "", url: "https://github.com/astral-sh/uv", role: "Paket yönetimi" },
      ],
    },
  ],
  closing: "FL Studio, Image-Line'ın ürünüdür. Auralith'in Image-Line ile bağlantısı yoktur.",
};
