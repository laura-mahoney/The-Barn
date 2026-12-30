"use strict";

// "More" on an alert opens what happened. Escape and Close are built into the browser's dialogs.
document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-opens]");
    if (button) {
        document.getElementById(button.dataset.opens).showModal();
        return;
    }

    // a click outside the box counts as a click on the dialog
    if (event.target.matches("dialog")) {
        const box = event.target.getBoundingClientRect();
        if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) {
            event.target.close();
        }
    }
});
