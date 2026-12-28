"use strict";

// Draws the friendships from data-src into each .graph. With data-dog, that dog stays in the middle.

function drawFriends(box, {dogs, friendships}) {
    const center = Number(box.dataset.dog) || null;

    if (!dogs.length) {
        box.classList.add("empty");
        box.textContent = "No play sessions yet.";
        return;
    }

    const width = box.clientWidth;
    const height = box.clientHeight;
    const radius = center ? 32 : Math.max(22, Math.min(40, width / 24));
    const most = d3.max(friendships, (d) => d.times);

    const svg = d3.select(box).append("svg").attr("viewBox", [0, 0, width, height]);

    svg.append("clipPath").attr("id", "round").append("circle").attr("r", radius);

    const lines = svg.append("g").selectAll("line").data(friendships).join("line")
        .attr("stroke-width", (d) => 1.5 + 7 * d.times / most);

    const nodes = svg.append("g").selectAll("a").data(dogs).join("a")
        .attr("href", (d) => d.url)
        .attr("aria-label", (d) => d.name);

    nodes.append("circle").attr("r", radius + 3);
    nodes.append("image")
        .attr("href", (d) => d.photo)
        .attr("x", -radius).attr("y", -radius)
        .attr("width", radius * 2).attr("height", radius * 2)
        .attr("clip-path", "url(#round)")
        .attr("preserveAspectRatio", "xMidYMid slice");
    nodes.append("text").attr("y", radius + 19).text((d) => d.name);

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
    }

    // in the whole barn's graph, dogs keep enough distance to fill the box evenly
    const spacing = center ? radius + 14 : Math.max(radius + 14, 0.46 * Math.sqrt(width * height / dogs.length));

    const simulation = d3.forceSimulation(dogs)
        .force("link", d3.forceLink(friendships).id((d) => d.id).distance(radius * 3.6)
            .strength(center ? 0.25 : (d) => 0.12 * d.times / most))
        .force("charge", d3.forceManyBody().strength(-radius * (center ? 22 : 6)))
        .force("x", d3.forceX(width / 2).strength(0.05 * Math.min(1, height / width)))
        .force("y", d3.forceY(height / 2 - 8).strength(0.05 * Math.min(1, width / height)))
        .force("inside", keepInside)
        .force("collide", d3.forceCollide(spacing).iterations(4))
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

    const highlight = (dog) => {
        const near = (d) => !dog || d.source === dog || d.target === dog;
        const friends = new Set(friendships.filter(near).flatMap((d) => [d.source, d.target]));
        lines.classed("faded", (d) => !near(d));
        nodes.classed("faded", (d) => dog && !friends.has(d));
    };

    nodes.on("mouseenter focus", (event, d) => highlight(d)).on("mouseleave blur", () => highlight(null));
}

function listBestFriends(list, {dogs, friendships}) {
    const byId = new Map(dogs.map((dog) => [dog.id, dog]));

    friendships.slice(0, 6).forEach(({source, target, times}) => {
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
        count.textContent = `${times} shift${times === 1 ? "" : "s"} together`;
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

        drawFriends(box, data);
    } catch (error) {
        box.classList.add("empty");
        box.textContent = "The friendships couldn't be loaded. Refresh the page to try again.";
    }
});
