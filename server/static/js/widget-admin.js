/**
 * Manage the ordered widget slide editor on the competition admin page.
 */
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("widget-slideshow-form");
  const slideList = document.getElementById("widget-slides");
  const slideCount = document.getElementById("widget-slide-count");
  const addButton = document.getElementById("widget-add-slide");
  const slideTemplate = document.getElementById("widget-slide-template");

  if (!form || !slideList || !slideCount || !addButton || !slideTemplate) return;

  /** Show and validate only the fields used by the selected slide type. */
  function updateSlideFields(slide) {
    const type = slide.querySelector("[data-slide-type]").value;
    slide.querySelectorAll("[data-slide-field]").forEach((field) => {
      const active = field.dataset.slideField === type;
      field.hidden = !active;
      field.querySelectorAll("input, select, textarea").forEach((input) => {
        input.disabled = !active;
        input.required =
          active &&
          (input.dataset.nameKey === "category_id" ||
            input.dataset.nameKey === "content" ||
            (input.dataset.nameKey === "image" &&
              !field.querySelector(".widget-image-preview")));
      });
    });
  }

  /** Reindex form fields after slides are added, removed, or reordered. */
  function synchronizeSlides() {
    const slides = Array.from(slideList.querySelectorAll("[data-widget-slide]"));
    slides.forEach((slide, index) => {
      slide.querySelectorAll("[data-name-key]").forEach((field) => {
        field.name = `${field.dataset.nameKey}_${index}`;
      });
      slide.querySelector("[data-slide-up]").disabled = index === 0;
      slide.querySelector("[data-slide-down]").disabled =
        index === slides.length - 1;
      updateSlideFields(slide);
    });
    slideCount.value = String(slides.length);
    addButton.disabled = slides.length >= 20;
  }

  /** Add a blank slide editor to the playlist. */
  addButton.addEventListener("click", () => {
    if (slideList.querySelectorAll("[data-widget-slide]").length >= 20) return;
    const slide = slideTemplate.content.firstElementChild.cloneNode(true);
    slideList.appendChild(slide);
    synchronizeSlides();
  });

  /** Keep each slide's type-specific fields synchronized with its selector. */
  slideList.addEventListener("change", (event) => {
    if (event.target.matches("[data-slide-type]")) {
      updateSlideFields(event.target.closest("[data-widget-slide]"));
    }
  });

  /** Handle slide removal and ordering controls. */
  slideList.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    const slide = button?.closest("[data-widget-slide]");
    if (!button || !slide) return;

    if (button.hasAttribute("data-slide-remove")) {
      slide.remove();
    } else if (button.hasAttribute("data-slide-up") && slide.previousElementSibling) {
      slideList.insertBefore(slide, slide.previousElementSibling);
    } else if (
      button.hasAttribute("data-slide-down") &&
      slide.nextElementSibling
    ) {
      slideList.insertBefore(slide.nextElementSibling, slide);
    }
    synchronizeSlides();
  });

  form.addEventListener("submit", synchronizeSlides);
  synchronizeSlides();
});
