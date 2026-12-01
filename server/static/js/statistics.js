document.addEventListener("DOMContentLoaded", () => {
  const shooter_selector = document.getElementById("shooter_selector");
  const dates_selector = document.getElementById("dates_selector");
  const api_shooters = "/api/shooters/name/all";

  async function get_all_shooters() {
    const request = await fetch(api_shooters);
    const reponse = await request.json();
    reponse.shooters_number.forEach(append_shooter_name);
    reponse.dates.forEach(append_dates);
    restore_selection(shooter_selector);
    restore_selection(dates_selector);
  }
  function restore_selection(selector) {
    // select the option matching the current URL, if any
    const selected = selector.dataset.selected;
    if (selected) {
      selector.value = selected;
    }
  }
  function append_shooter_name(item) {
    const new_option = document.createElement("option");
    new_option.value = item[0];
    new_option.text = item[2];

    shooter_selector.appendChild(new_option);
  }
  function append_dates(item) {
    const new_option = document.createElement("option");
    const date = new Date(item);
    const formattedDate = date.toISOString().split("T")[0]; // **2026-11-12**
    new_option.value = formattedDate;
    new_option.text = formattedDate;

    dates_selector.appendChild(new_option);
  }

  get_all_shooters();

  const form = shooter_selector.closest("form");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const shooter = shooter_selector.value;
    const date = dates_selector.value;
    if (shooter) {
      window.location.href = `/statistics/${shooter}/${date}`;
    }
  });
});
