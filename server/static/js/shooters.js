"use strict";

/*
 * Shooters page : click on a shooter to edit him in a popup.
 * Same behaviour as the groups page (native <dialog>, Escape closes it).
 */
(() => {
    const dialog = document.getElementById("shooter-dialog");
    if (!dialog) return;

    const editForm = document.getElementById("edit-shooter-form");
    const idBadge = document.getElementById("shooter-dialog-id");
    const heading = document.getElementById("shooter-dialog-heading");
    const saveButton = document.getElementById("save-shooter-button");
    const createButton = document.getElementById("create-shooter-button");

    createButton.addEventListener("click", () => {
        editForm.action = createButton.dataset.createUrl;
        editForm.elements["number"].value = "";
        editForm.elements["name"].value = "";
        editForm.elements["birthdate"].value = "";
        editForm.elements["society"].value = "";

        const errors = dialog.querySelector("[data-edit-errors]");
        if (errors) errors.remove();

        idBadge.textContent = "";
        heading.textContent = "Create shooter";
        saveButton.textContent = "Create shooter";
        dialog.showModal();
        if (window.matchMedia("(hover: hover)").matches) {
            editForm.elements["number"].focus();
        }
    });

    /**
     * Fill the popup with the data of a table row, then open it.
     * @param {HTMLTableRowElement} row - row with the data-* attributes of a shooter.
     */
    function openFromRow(row) {
        const data = row.dataset;

        // the form posts to the URL of this shooter
        editForm.action = data.editUrl;

        editForm.elements["number"].value = data.number;
        editForm.elements["name"].value = data.name;
        editForm.elements["birthdate"].value = data.birthdate;
        editForm.elements["society"].value = data.societyId;

        // errors of a previous submit do not belong to this shooter
        const errors = dialog.querySelector("[data-edit-errors]");
        if (errors) errors.remove();

        idBadge.textContent = `#${data.shooterId}`;
        heading.textContent = "Edit shooter";
        saveButton.textContent = "Save changes";
        dialog.showModal();

        // with a mouse : ready to type. On a touch screen we do not focus the
        // field, because the keyboard would hide half of the popup.
        if (window.matchMedia("(hover: hover)").matches) {
            editForm.elements["name"].focus();
        }
    }

    // one listener on the table (event delegation) : works for every row
    document
        .querySelector(".shooters-table")
        .addEventListener("click", (event) => {
            const row = event.target.closest("tr[data-shooter-id]");
            if (row) openFromRow(row);
        });

    // close with the X and Cancel buttons
    dialog.querySelectorAll("[data-close]").forEach((button) => {
        button.addEventListener("click", () => dialog.close());
    });

    // close with a click on the dark background (the dialog has no padding,
    // so a click that targets the dialog itself is outside of its content)
    dialog.addEventListener("click", (event) => {
        if (event.target === dialog) dialog.close();
    });

    // the server sends the page with the popup already filled when the edit
    // has errors : we only have to open it
    if (dialog.hasAttribute("data-autoopen")) dialog.showModal();
})();
