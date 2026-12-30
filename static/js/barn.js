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

// on phones, a link at the top saves scrolling past every dog
const startLink = document.querySelector(".jump a");

if (startLink) {
    startLink.addEventListener("click", () => { document.querySelector("#startShift").open = true; });
}

// a browser can bring this page back from memory, with dogs on it that have been done since
if (document.querySelector("#latestShift")) {
    window.addEventListener("pageshow", (event) => {
        if (event.persisted) {
            location.reload();
        }
    });
}

const crewPicker = document.querySelector("#crewPicker");

if (crewPicker) {
    const boxes = [...document.querySelectorAll("#crewBoxes input")];
    const search = document.querySelector("#crewSearch");
    const matches = document.querySelector("#crewMatches");
    const picked = document.querySelector("#pickedCrew");
    const status = document.querySelector("#crewStatus");
    const nameOf = (box) => box.nextElementSibling.textContent;
    let shown = [];
    let active = -1;

    const point = (index) => {
        active = index;
        [...matches.children].forEach((row, i) => row.setAttribute("aria-selected", i === index));

        if (shown[index]) {
            search.setAttribute("aria-activedescendant", matches.children[index].id);
            matches.children[index].scrollIntoView({block: "nearest"});
        } else {
            search.removeAttribute("aria-activedescendant");
        }
    };

    const close = () => {
        matches.hidden = true;
        search.setAttribute("aria-expanded", "false");
        point(-1);
    };

    const open = () => {
        // match the start of a name or initial, so "ja" finds Jackie X. but not Anicka J.
        const words = search.value.trim().toLowerCase().replace(/\s+/g, " ");
        shown = boxes.filter((box) => !box.checked && ` ${nameOf(box).toLowerCase()}`.includes(` ${words}`));

        matches.replaceChildren(...shown.map((box) => {
            const row = document.createElement("li");
            row.id = `crew-${box.value}`;
            row.setAttribute("role", "option");
            row.textContent = nameOf(box);
            row.addEventListener("click", () => pick(box));
            return row;
        }));
        if (!shown.length) {
            const row = document.createElement("li");
            row.className = "none";
            row.textContent = words ? "Nobody by that name" : "Everyone is on this shift";
            matches.append(row);
        }

        matches.hidden = false;
        matches.scrollTop = 0;
        search.setAttribute("aria-expanded", "true");
        status.textContent = words ? `${shown.length} found` : "";
        point(words && shown.length ? 0 : -1);
        warn();
    };

    // a half-typed name would be left off the shift without anyone noticing
    const warn = () => search.setCustomValidity(search.value.trim() ? "Pick a name from the list, or clear this box." : "");

    const showPicked = () => {
        picked.replaceChildren(...boxes.filter((box) => box.checked).map((box) => {
            const row = document.createElement("li");
            const remove = document.createElement("button");
            remove.type = "button";
            remove.textContent = nameOf(box);
            remove.setAttribute("aria-label", `Remove ${nameOf(box)}`);
            remove.addEventListener("click", () => {
                box.checked = false;
                status.textContent = `${nameOf(box)} removed`;
                showPicked();
                (picked.querySelector("button") || search).focus({preventScroll: true});
                close();
            });
            row.append(remove);
            return row;
        }));
        picked.hidden = !picked.children.length;
    };

    const pick = (box) => {
        box.checked = true;
        search.value = "";
        warn();
        showPicked();
        close();
        status.textContent = `${nameOf(box)} added`;
    };

    search.addEventListener("input", open);
    search.addEventListener("click", open);
    search.addEventListener("blur", close);
    // keep the cursor in the box while a name is clicked
    matches.addEventListener("mousedown", (event) => event.preventDefault());

    search.addEventListener("keydown", (event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (matches.hidden) {
                open();
            }
            if (shown.length) {
                const step = event.key === "ArrowDown" ? 1 : -1;
                point(active < 0 ? (step > 0 ? 0 : shown.length - 1) : (active + step + shown.length) % shown.length);
            }
        } else if (event.key === "Enter" && !matches.hidden) {
            event.preventDefault();
            if (shown[active]) {
                pick(shown[active]);
            }
        } else if (event.key === "Escape") {
            close();
        }
    });

    document.querySelector("#crewBoxes").hidden = true;
    crewPicker.hidden = false;
    showPicked();
    // going back to this page can bring earlier choices back after the script has run
    window.addEventListener("pageshow", showPicked);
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

const inDemo = Boolean(document.querySelector(".demo-note"));
const unsaved = new Set();

// "What happened?" is only asked, and only sent, while a dog is picked
function askWhatHappened(form) {
    const picked = Boolean(form.querySelector("[name=clash]:checked"));
    form.querySelector(".what-happened").hidden = !picked;
    form.elements["what-happened"].disabled = !picked;
}

// after reporting two dogs, both of their forms on this page warn about it
function keepApart(dogId, other, whatHappened) {
    const form = document.querySelector(`#dog-${dogId} .pupdateForm`);
    if (!form) {
        return;
    }

    const row = document.createElement("li");
    row.className = "alert";
    const words = document.createElement("p");
    const name = document.createElement("b");
    name.textContent = `Keep apart from ${other.name}.`;
    words.append(name, ` ${whatHappened}`);
    row.append(document.querySelector("#warningSign").content.cloneNode(true), words);
    form.querySelector(".alerts").append(row);

    form.querySelector(`[name=playmate][value="${other.dog}"]`)?.parentElement.classList.add("apart");
    form.querySelector(`[name=clash][value="${other.dog}"]`)?.parentElement.remove();
    askWhatHappened(form);
}

// resolves to whether it saved
async function savePupdate(form) {
    const card = form.closest(".pupdate");
    const button = form.querySelector("button");
    const problem = form.querySelector(".problem");

    button.disabled = true;
    problem.textContent = "";
    problem.classList.remove("demo");
    // anything typed while this is saving makes it unsaved again
    unsaved.delete(form);
    const whatHappened = form.elements["what-happened"].value;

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
        const {pupdate, alerts} = await answer.json();
        form.elements["pupdate-id"].value = pupdate;

        const dog = {dog: form.elements["dog-id"].value, name: card.querySelector("summary span").textContent};
        alerts.forEach((other) => {
            keepApart(dog.dog, other, whatHappened);
            keepApart(other.dog, dog, whatHappened);
        });
        // an alert is only reported once
        if (alerts.length && form.elements["what-happened"].value === whatHappened) {
            form.elements["what-happened"].value = "";
        }

        card.classList.add("done");

        const done = document.querySelectorAll(".pupdate.done").length;
        document.querySelector("#doneCount").textContent = done;
        document.querySelector("#doneBar").value = done;
        return true;
    } catch (error) {
        unsaved.add(form);
        problem.textContent = error instanceof TypeError
            ? "Couldn't reach the barn. Check your connection and try again."
            : error.message;
        return false;
    } finally {
        button.disabled = false;
    }
}

document.querySelectorAll(".pupdateForm").forEach((form) => {
    form.addEventListener("input", () => {
        unsaved.add(form);
        askWhatHappened(form);
    });
    // going back to this page can bring earlier choices back after the script has run
    window.addEventListener("pageshow", () => askWhatHappened(form));
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (await savePupdate(form) && !unsaved.has(form)) {
            const card = form.closest(".pupdate");
            card.open = false;
            card.querySelector("summary").focus();
        }
    });
});

const generalNotes = document.querySelector("#generalNotes");

if (generalNotes && !inDemo) {
    generalNotes.addEventListener("input", () => unsaved.add(generalNotes));

    // finishing the shift saves any dog that was written about but not saved
    generalNotes.addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = generalNotes.querySelector("button");
        button.disabled = true;

        for (const form of [...unsaved].filter((form) => form !== generalNotes)) {
            if (!await savePupdate(form)) {
                const card = form.closest(".pupdate");
                card.open = true;
                card.scrollIntoView();
                button.disabled = false;
                return;
            }
        }

        unsaved.clear();
        generalNotes.submit();
    });

    // the browser asks before leaving with something unsaved
    window.addEventListener("beforeunload", (event) => {
        if (unsaved.size) {
            event.preventDefault();
        }
    });
}

// a link to one dog opens its form
const openLinkedDog = () => {
    // :target isn't set yet when a page first runs its scripts
    const card = document.getElementById(location.hash.slice(1));
    if (card?.matches(".pupdate")) {
        card.open = true;
        card.scrollIntoView();
    }
};

window.addEventListener("hashchange", openLinkedDog);
openLinkedDog();
