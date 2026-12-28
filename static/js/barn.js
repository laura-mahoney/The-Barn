"use strict";

/////////// dashboard

const newShift = document.querySelector("#newShift");

if (newShift) {
    // a shift usually starts now, in local time
    const now = new Date();
    const two = (number) => String(number).padStart(2, "0");
    newShift.date.value = `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
    newShift.time.value = `${two(now.getHours())}:${two(now.getMinutes())}`;
}

const support = document.querySelectorAll("[name=support]");

if (support.length) {
    const nameSupport = () => {
        const names = [...support].filter((box) => box.checked).map((box) => box.nextElementSibling.textContent);
        document.querySelector("#supportNames").textContent = names.join(", ") || "nobody else";
    };

    support.forEach((box) => box.addEventListener("change", nameSupport));
    nameSupport();
}

const dogSearch = document.querySelector("#dogSearch");

if (dogSearch) {
    const dogs = [...document.querySelectorAll("#dogs li")];

    const search = () => {
        const words = dogSearch.value.trim().toLowerCase();
        dogs.forEach((dog) => { dog.hidden = !dog.dataset.search.includes(words); });
        document.querySelector("#noDogs").hidden = dogs.some((dog) => !dog.hidden);
    };

    dogSearch.addEventListener("input", search);
    search();
}


/////////// shift page: one pupdate form per dog

async function savePupdate(event) {
    event.preventDefault();

    const form = event.target;
    const card = form.closest(".pupdate");
    const button = form.querySelector("button");
    const problem = form.querySelector(".problem");

    button.disabled = true;
    problem.textContent = "";
    problem.classList.remove("demo");

    try {
        const answer = await fetch(form.action, {method: "POST", body: new FormData(form)});

        if (answer.status === 401) {
            throw new Error("You've been signed out. Copy your notes, then sign in again.");
        }
        if (!answer.ok) {
            const {error, demo} = await answer.json().catch(() => ({}));
            problem.classList.toggle("demo", Boolean(demo));
            throw new Error(error || "That didn't save. Please try again.");
        }

        // from now on this form changes the pupdate it just made
        form.elements["pupdate-id"].value = (await answer.json()).pupdate;
        card.classList.add("done");
        card.open = false;
        card.querySelector("summary").focus();

        const done = document.querySelectorAll(".pupdate.done").length;
        document.querySelector("#doneCount").textContent = done;
        document.querySelector("#doneBar").value = done;
    } catch (error) {
        problem.textContent = error instanceof TypeError
            ? "Couldn't reach the barn. Check your connection and try again."
            : error.message;
    } finally {
        button.disabled = false;
    }
}

document.querySelectorAll(".pupdateForm").forEach((form) => form.addEventListener("submit", savePupdate));
