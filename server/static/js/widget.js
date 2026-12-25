/**
 * Display the active competition slideshow after the target grid.
 */
document.addEventListener("DOMContentLoaded", () => {
  const widget = document.getElementById("target-widget");
  const content = document.getElementById("target-widget-content");
  if (!widget || !content) return;

  const CONFIG_URL = "/api/widget/current";
  let configuration = null;
  let serverOffsetMs = 0;
  let lastCycle = null;
  let cycleTimeout = null;
  let renderSequence = 0;

  /** Calculate the synchronized slideshow cycle using server time. */
  function currentCycle() {
    if (!configuration?.enabled || !configuration.slides.length) return null;
    const intervalMs = configuration.delay_seconds * 1000;
    const tick = Math.floor((Date.now() + serverOffsetMs) / intervalMs);
    const slideIndex =
      ((tick % configuration.slides.length) + configuration.slides.length) %
      configuration.slides.length;
    return { tick, slideIndex, intervalMs };
  }

  /** Append inline Markdown formatting using only safe DOM text nodes. */
  function appendInlineMarkdown(parent, text) {
    const pattern = /\*\*(.+?)\*\*|__(.+?)__|\*(.+?)\*|_(.+?)_/g;
    let start = 0;
    let match;
    while ((match = pattern.exec(text)) !== null) {
      parent.append(document.createTextNode(text.slice(start, match.index)));
      const element = document.createElement(
        match[1] || match[2] ? "strong" : "em",
      );
      element.textContent = match[1] || match[2] || match[3] || match[4];
      parent.append(element);
      start = pattern.lastIndex;
    }
    parent.append(document.createTextNode(text.slice(start)));
  }

  /** Convert headings, paragraphs, bold text, and italics into safe elements. */
  function renderMarkdown(text) {
    const fragment = document.createDocumentFragment();
    let paragraph = null;

    function finishParagraph() {
      if (paragraph) {
        fragment.append(paragraph);
        paragraph = null;
      }
    }

    text.split(/\r?\n/).forEach((line) => {
      const heading = /^(#{1,6})\s+(.+)$/.exec(line);
      if (heading) {
        finishParagraph();
        const element = document.createElement(`h${heading[1].length}`);
        appendInlineMarkdown(element, heading[2]);
        fragment.append(element);
      } else if (!line.trim()) {
        finishParagraph();
      } else {
        if (!paragraph) paragraph = document.createElement("p");
        else paragraph.append(document.createElement("br"));
        appendInlineMarkdown(paragraph, line);
      }
    });
    finishParagraph();
    return fragment;
  }

  /** Replace the current slide with a plain-text status message. */
  function showMessage(message, className = "target-widget-message") {
    const element = document.createElement("p");
    element.className = className;
    element.textContent = message;
    content.replaceChildren(element);
  }

  /** Render the latest five official category standings as a table. */
  function showLeaderboard(data) {
    const heading = document.createElement("h2");
    heading.textContent = data.category;
    const table = document.createElement("table");
    table.className = "target-widget-leaderboard";
    const head = document.createElement("thead");
    const headerRow = document.createElement("tr");
    const isGroupCategory = data.category_type === "group";
    const headings = isGroupCategory
      ? ["Place", "Group", "Shooters", "Score"]
      : ["Place", "Shooter", "Score"];
    headings.forEach((label) => {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = label;
      headerRow.append(cell);
    });
    head.append(headerRow);
    const body = document.createElement("tbody");
    data.entries.forEach((entry, index) => {
      const row = document.createElement("tr");
      const values = [String(entry.place), entry.name];
      if (isGroupCategory) values.push(entry.members.join(", "));
      values.push(`${entry.score} (${entry.score_base100})`);
      values.forEach((value) => {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.append(cell);
      });
      body.append(row);
    });
    if (!data.entries.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = headings.length;
      cell.textContent = isGroupCategory
        ? "No ranked groups yet."
        : "No ranked shooters yet.";
      row.append(cell);
      body.append(row);
    }
    table.append(head, body);
    content.replaceChildren(heading, table);
  }

  /** Load and render a slide, refreshing scores before showing a leaderboard. */
  async function renderSlide(cycle) {
    const slide = configuration.slides[cycle.slideIndex];
    const sequence = ++renderSequence;
    widget.hidden = false;

    if (slide.type === "leaderboard") {
      showMessage("Loading the latest scores…");
      try {
        const response = await fetch(
          `/api/widget/leaderboard/${encodeURIComponent(slide.category_id)}`,
          { cache: "no-store", headers: { Accept: "application/json" } },
        );
        if (!response.ok) {
          throw new Error(`Leaderboard request failed (${response.status}).`);
        }
        const data = await response.json();
        if (sequence !== renderSequence || currentCycle()?.tick !== cycle.tick) {
          return;
        }
        showLeaderboard(data);
      } catch (error) {
        if (sequence === renderSequence) {
          console.error("Could not load the widget leaderboard:", error);
          showMessage("Scores could not be loaded. Retrying on the next cycle.");
        }
      }
      return;
    }

    if (slide.type === "image") {
      const image = document.createElement("img");
      image.className = "target-widget-image";
      image.src = slide.image_url;
      image.alt = "Competition widget slide";
      image.addEventListener("error", () => {
        if (sequence === renderSequence) {
          showMessage("The widget image could not be loaded.");
        }
      });
      content.replaceChildren(image);
      return;
    }

    content.replaceChildren(renderMarkdown(slide.content || ""));
  }

  /** Schedule the next slide boundary and hide an inactive widget. */
  function scheduleNextCycle() {
    if (cycleTimeout) clearTimeout(cycleTimeout);
    const cycle = currentCycle();
    if (!cycle) {
      widget.hidden = true;
      content.replaceChildren();
      lastCycle = null;
      return;
    }

    if (cycle.tick !== lastCycle) {
      lastCycle = cycle.tick;
      renderSlide(cycle);
    }

    const elapsed = (Date.now() + serverOffsetMs) % cycle.intervalMs;
    const untilNextCycle = cycle.intervalMs - elapsed;
    cycleTimeout = setTimeout(scheduleNextCycle, Math.max(50, untilNextCycle + 20));
  }

  /** Refresh slideshow settings and keep separate displays synchronized. */
  async function refreshConfiguration() {
    try {
      const response = await fetch(CONFIG_URL, {
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        throw new Error(`Widget configuration request failed (${response.status}).`);
      }
      const next = await response.json();
      const signature = JSON.stringify({
        enabled: next.enabled,
        delay_seconds: next.delay_seconds,
        slides: next.slides,
      });
      const previousSignature = configuration
        ? JSON.stringify({
            enabled: configuration.enabled,
            delay_seconds: configuration.delay_seconds,
            slides: configuration.slides,
          })
        : null;
      configuration = next;
      serverOffsetMs = next.server_time_ms - Date.now();
      if (signature !== previousSignature) lastCycle = null;
      scheduleNextCycle();
    } catch (error) {
      console.error("Could not refresh the widget configuration:", error);
      if (!configuration) widget.hidden = true;
    } finally {
      setTimeout(refreshConfiguration, 15_000);
    }
  }

  refreshConfiguration();
});
