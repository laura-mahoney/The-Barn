"use strict";

// The barn's map shows close friends and dogs to keep apart. A dog's own page shows that dog in the middle.

const shifts = (times) => `${times} shift${times === 1 ? "" : "s"}`;
const inList = new Intl.ListFormat("en");

// one line per pair: a pair that should be kept apart is only ever drawn in red
function linesBetween({friendships, alerts}) {
    const key = ({source, target}) => `${source}-${target}`;
    const apart = new Set(alerts.map(key));
    return [...friendships.filter((pair) => !apart.has(key(pair))), ...alerts.map((alert) => ({...alert, apart: true}))];
}

function drawPhotos(svg, nodes, radius) {
    svg.append("clipPath").attr("id", "round").append("circle").attr("r", radius);
    nodes.append("circle").attr("r", radius + 3);
    nodes.append("image")
        .attr("href", (d) => d.photo)
        .attr("x", -radius).attr("y", -radius)
        .attr("width", radius * 2).attr("height", radius * 2)
        .attr("clip-path", "url(#round)")
        .attr("preserveAspectRatio", "xMidYMid slice");
    nodes.append("text").attr("y", radius + 19).text((d) => d.name);
}

function drawStops(svg, pairs) {
    const stops = svg.append("g").selectAll("g").data(pairs.filter((d) => d.apart)).join("g").attr("class", "stop");
    stops.append("circle").attr("r", 12);
    stops.append("path").attr("d", "M-4.5,-4.5 4.5,4.5 M4.5,-4.5 -4.5,4.5");
    return stops;
}


/////////// one dog and its friends

function drawFriends(box, data) {
    const {dogs} = data;
    const pairs = linesBetween(data);
    const center = Number(box.dataset.dog);
    const width = box.clientWidth;
    const height = box.clientHeight;
    const radius = 32;
    const most = d3.max(pairs, (d) => d.times) || 1;

    const svg = d3.select(box).append("svg").attr("viewBox", [0, 0, width, height]);

    const lines = svg.append("g").selectAll("line").data(pairs).join("line")
        .classed("apart", (d) => d.apart)
        .attr("stroke-width", (d) => 1.5 + 7 * (d.times || 0) / most);
    const stops = drawStops(svg, pairs);

    const nodes = svg.append("g").selectAll("a").data(dogs).join("a")
        .attr("href", (d) => d.url)
        .attr("aria-label", (d) => d.name);
    drawPhotos(svg, nodes, radius);

    dogs.filter((d) => d.id === center).forEach((d) => { d.fx = width / 2; d.fy = height / 2 - 8; });

    // start as a ring around the middle that already has the shape of the box
    dogs.forEach((d, i) => {
        const angle = 2 * Math.PI * i / dogs.length;
        d.x = width / 2 + Math.cos(angle) * width / 3;
        d.y = height / 2 + Math.sin(angle) * height / 3;
    });

    const inside = (value, size, below) => Math.max(radius + 6, Math.min(size - radius - below, value));

    function keepInside() {
        dogs.forEach((d) => { d.x = inside(d.x, width, 6); d.y = inside(d.y, height, 26); });
    }

    function place() {
        keepInside();
        nodes.attr("transform", (d) => `translate(${d.x},${d.y})`);
        lines.attr("x1", (d) => d.source.x).attr("y1", (d) => d.source.y)
            .attr("x2", (d) => d.target.x).attr("y2", (d) => d.target.y);
        stops.attr("transform", (d) => `translate(${(d.source.x + d.target.x) / 2},${(d.source.y + d.target.y) / 2})`);
    }

    const simulation = d3.forceSimulation(dogs)
        .force("link", d3.forceLink(pairs).id((d) => d.id).distance(radius * 3.6).strength(0.25))
        .force("charge", d3.forceManyBody().strength(-radius * 22))
        .force("x", d3.forceX(width / 2).strength(0.05 * Math.min(1, height / width)))
        .force("y", d3.forceY(height / 2 - 8).strength(0.05 * Math.min(1, width / height)))
        .force("inside", keepInside)
        .force("collide", d3.forceCollide(radius + 14).iterations(4))
        .stop();

    // settle first, so the graph appears finished and only moves when it's dragged
    simulation.tick(300);
    place();
    simulation.on("tick", place);

    nodes.call(d3.drag()
        .on("start", (event, d) => { d.fx = d.x; d.fy = d.y; })
        .on("drag", (event, d) => { simulation.alphaTarget(0.2).restart(); d.fx = event.x; d.fy = event.y; })
        .on("end", (event, d) => {
            simulation.alphaTarget(0);
            if (d.id !== center) { d.fx = null; d.fy = null; }
        }));
}


/////////// the whole barn

// splits the dogs into groups that are joined by lines
function findGroups(dogs, pairs) {
    const left = new Set(dogs);
    const groups = [];

    while (left.size) {
        const group = [left.values().next().value];
        left.delete(group[0]);
        // the list grows while it's being walked, until nobody new is joined to it
        for (const dog of group) {
            pairs.forEach(({source, target}) => {
                const next = source === dog ? target : target === dog ? source : null;
                if (left.delete(next)) { group.push(next); }
            });
        }
        groups.push(group);
    }
    return groups;
}

// how hard a group is to read: lines that cross, and lines that run behind another dog
function countTangles(group, pairs, radius) {
    const side = (a, b, c) => Math.sign((b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x));
    let tangles = 0;

    pairs.forEach(({source: a, target: b}, i) => {
        pairs.slice(i + 1).forEach(({source: c, target: d}) => {
            if (new Set([a, b, c, d]).size === 4 && side(a, b, c) !== side(a, b, d) && side(c, d, a) !== side(c, d, b)) {
                tangles += 1;
            }
        });
        group.forEach((dog) => {
            if (dog === a || dog === b) { return; }
            const along = ((dog.x - a.x) * (b.x - a.x) + (dog.y - a.y) * (b.y - a.y)) / ((b.x - a.x) ** 2 + (b.y - a.y) ** 2 || 1);
            const away = Math.hypot(dog.x - a.x - along * (b.x - a.x), dog.y - a.y - along * (b.y - a.y));
            if (along > 0 && along < 1 && away < radius + 8) { tangles += 3; }
        });
    });
    return tangles;
}

// tries many arrangements of a group inside its part of the map, and keeps the clearest
function arrange(group, pairs, alerts, {x0, x1, y0, y1}, radius, random) {
    const middle = [(x0 + x1) / 2, (y0 + y1) / 2];
    const within = (value, low, high) => low > high ? (low + high) / 2 : Math.max(low, Math.min(high, value));
    const keepInside = () => group.forEach((d) => {
        d.x = within(d.x, x0 + radius + 8, x1 - radius - 8);
        d.y = within(d.y, y0 + radius + 8, y1 - radius - 28);
    });

    let best = null;
    for (let attempt = 0; attempt < (group.length > 2 ? 60 : 1); attempt += 1) {
        group.forEach((d) => {
            d.vx = d.vy = 0;
            d.x = middle[0] + (random() - 0.5) * (x1 - x0) * 0.8;
            d.y = middle[1] + (random() - 0.5) * (y1 - y0) * 0.8;
        });
        d3.forceSimulation(group)
            .force("link", d3.forceLink(pairs).distance(radius * 3.6).strength(0.5))
            .force("charge", d3.forceManyBody().strength(-radius * 45))
            .force("x", d3.forceX(middle[0]).strength(0.08))
            .force("y", d3.forceY(middle[1]).strength(0.12))
            .force("collide", d3.forceCollide(radius + 16))
            .force("inside", keepInside)
            .stop().tick(160);
        keepInside();

        const tangles = countTangles(group, [...pairs, ...alerts], radius);
        if (!best || tangles < best.tangles) {
            best = {tangles, spots: group.map((d) => [d.x, d.y])};
        }
    }
    group.forEach((d, i) => { [d.x, d.y] = best.spots[i]; });
}

function drawMap(box, data) {
    const {dogs} = data;
    const byId = new Map(dogs.map((dog) => [dog.id, dog]));
    const pairs = linesBetween(data).map((pair) => ({...pair, source: byId.get(pair.source), target: byId.get(pair.target)}));

    // close friends have played together nearly as often as the closest pair has
    const most = d3.max(pairs, (d) => d.times) || 1;
    const enough = Math.ceil(most * 0.8);
    const isClose = (d) => d.times >= enough;
    const close = pairs.filter(isClose);
    document.querySelector("#closeMeans").textContent = `They've played together on ${enough === most ? "" : "at least "}${shifts(enough)}.`;

    const width = box.clientWidth;
    const radius = width < 600 ? 23 : 35;
    const height = Math.max(320, Math.round(dogs.length * (radius * 5.4) ** 2 / width));

    // every group gets a part of the map as big as the group
    const groups = findGroups(dogs, close);
    const parts = d3.treemap().size([width, height])(d3.hierarchy({children: groups.map((group) => ({group}))})
        .sum((d) => d.group ? Math.max(1.5, d.group.length) : 0).sort((a, b) => b.value - a.value));
    const random = d3.randomLcg(0.7);
    const alerts = pairs.filter((d) => d.apart);
    const arrangeAll = () => parts.leaves().forEach((part) => {
        const {group} = part.data;
        const inside = (d) => group.includes(d.source) && group.includes(d.target);
        arrange(group, close.filter(inside), alerts.filter(inside), part, radius, random);
    });

    // red lines can join different groups. If they cross or run behind another dog, try again for a while.
    const started = performance.now();
    let best = null;
    do {
        arrangeAll();
        const tangles = countTangles(dogs, alerts, radius);
        if (!best || tangles < best.tangles) {
            best = {tangles, spots: dogs.map((d) => [d.x, d.y])};
        }
    } while (best.tangles && performance.now() - started < 600);
    dogs.forEach((d, i) => { [d.x, d.y] = best.spots[i]; });

    const svg = d3.select(box).append("svg").attr("viewBox", [0, 0, width, height]);
    const lines = svg.append("g").selectAll("line").data(pairs).join("line")
        .classed("apart", (d) => d.apart)
        .attr("stroke-width", (d) => 1.5 + 6 * (d.times || 0) / most)
        .attr("x1", (d) => d.source.x).attr("y1", (d) => d.source.y)
        .attr("x2", (d) => d.target.x).attr("y2", (d) => d.target.y);
    const alertsFor = (dog) => alerts.filter((d) => d.source === dog || d.target === dog).length;
    const nodes = svg.append("g").selectAll("g").data(dogs).join("g")
        .attr("class", "dog").attr("role", "button").attr("tabindex", 0)
        .attr("aria-label", (d) => d.name + (alertsFor(d) ? `, keep apart from ${alertsFor(d)} other${alertsFor(d) === 1 ? "" : "s"}` : ""))
        .attr("transform", (d) => `translate(${d.x},${d.y})`);
    drawPhotos(svg, nodes, radius);

    // if there still isn't a clear way to draw the red lines, they wait until a dog is chosen, and until then each dog
    // says how many others to keep it apart from
    const showAlerts = !best.tangles;
    const counts = nodes.filter((d) => !showAlerts && alertsFor(d)).append("g").attr("class", "stop")
        .attr("transform", `translate(${radius * 0.75},${-radius * 0.75})`);
    counts.append("circle").attr("r", 12);
    counts.append("text").attr("class", "count").attr("y", 4.5).text(alertsFor);
    // each red cross sits on its line at the spot that's furthest from any photo
    const crossSpot = ({source, target}) => {
        const spots = d3.range(0.3, 0.71, 0.05)
            .map((along) => [source.x + along * (target.x - source.x), source.y + along * (target.y - source.y)]);
        return d3.greatest(spots, ([x, y]) => d3.min(dogs, (dog) => Math.hypot(dog.x - x, dog.y - y)));
    };
    const stops = drawStops(svg, pairs).attr("transform", (d) => `translate(${crossSpot(d)})`);

    const panel = document.querySelector("#chosenDog");
    const hint = panel.innerHTML;
    panel.hidden = false;
    let chosen = null;

    const show = () => {
        const has = (d) => d.source === chosen || d.target === chosen;
        const other = (d) => d.source === chosen ? d.target : d.source;
        const mine = pairs.filter(has);
        const apart = mine.filter((d) => d.apart);

        lines.attr("display", (d) => (chosen ? has(d) : isClose(d) || (d.apart && showAlerts)) ? null : "none");
        stops.attr("display", (d) => (chosen ? has(d) : showAlerts) ? null : "none");
        nodes.attr("aria-pressed", (d) => d === chosen)
            .classed("warned", (d) => apart.some((pair) => other(pair) === d))
            .classed("faded", (d) => chosen && d !== chosen && !mine.some((pair) => other(pair) === d));

        if (!chosen) {
            panel.innerHTML = hint;
            return;
        }

        const say = (words, className) => {
            const line = document.createElement("p");
            line.textContent = words;
            line.className = className || "";
            return line;
        };
        const friends = mine.filter((d) => !d.apart).map((d) => `${other(d).name} (${d.times})`);
        const link = document.createElement("a");
        link.href = chosen.url;
        link.textContent = `See ${chosen.name}'s page`;
        panel.replaceChildren(
            ...apart.map((d) => {
                const line = say(`Keep ${chosen.name} apart from ${other(d).name}`, "apart");
                const more = document.createElement("button");
                more.type = "button";
                more.dataset.opens = `alert-${d.id}`;
                more.textContent = "More";
                line.append(" ", more);
                return line;
            }),
            say(friends.length ? `${chosen.name} has played with ${inList.format(friends)}. The numbers are shifts together.`
                : `${chosen.name} hasn't played with any other dogs yet.`),
            link);
    };

    const choose = (dog) => {
        chosen = chosen === dog ? null : dog;
        show();

        // on a phone, the details can cover the dog they're about
        const photo = nodes.filter((d) => d === chosen).node();
        const covered = photo ? photo.getBoundingClientRect().bottom + 12 - panel.getBoundingClientRect().top : 0;
        if (covered > 0) { window.scrollBy({top: covered}); }
    };
    nodes.on("click", (event, d) => choose(d)).on("keydown", (event, d) => {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            choose(d);
        }
    });
    show();
}

function listBestFriends(list, data) {
    const byId = new Map(data.dogs.map((dog) => [dog.id, dog]));

    linesBetween(data).filter((pair) => !pair.apart).slice(0, 6).forEach(({source, target, times}) => {
        const item = document.createElement("li");
        const pair = [byId.get(source), byId.get(target)];

        pair.forEach((dog) => {
            const photo = new Image(56, 56);
            photo.src = dog.photo;
            photo.alt = "";
            item.append(photo);
        });

        const names = document.createElement("b");
        names.textContent = pair.map((dog) => dog.name).join(" and ");
        const count = document.createElement("span");
        count.textContent = `${shifts(times)} together`;
        item.append(names, count);
        list.append(item);
    });
}

document.querySelectorAll(".graph").forEach(async (box) => {
    try {
        const answer = await fetch(box.dataset.src);
        if (!answer.ok) { throw new Error(answer.status); }
        const data = await answer.json();

        const list = document.querySelector("#bestFriends");
        if (list) { listBestFriends(list, data); }

        if (!data.dogs.length) {
            box.classList.add("empty");
            box.textContent = "No play sessions yet.";
        } else if (box.dataset.dog) {
            drawFriends(box, data);
        } else {
            drawMap(box, data);
        }
    } catch (error) {
        box.classList.add("empty");
        box.textContent = "The friendships couldn't be loaded. Refresh the page to try again.";
    }
});
