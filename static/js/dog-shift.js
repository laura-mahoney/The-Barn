"use strict";

$(document).ready(function(){

/////////// dashboard: dog profiles and the intake form

var selectedDog = null;
var commandsChart = null;

function closeProfile(){
    selectedDog = null;
    $("#dogProfile").hide();
    $(".dogPicture").fadeTo("fast", 1);
}

function requestFailed(xhr){
    if(xhr.status == 401){
        window.location = "/sign_in";
        return;
    }
    $("#intakeData").text("Sorry, this dog's information couldn't be loaded.");
}

// notes come from crew members, so everything is added as text and never as HTML
function showIntakeData(results){
    var rows = [
        ["Latest Pupdate", results.recentnotes || "No pupdates yet"],
        ["Kennel", results.kennel],
        ["Breed", results.breed],
        ["Gender", results.gender],
        ["Altered", results.altered ? "Yes" : "No"],
        ["Age", results.age],
        ["Intake Date", results.intakedate]
    ];

    var panel = $("#intakeData").empty().append($("<h2>").text(results.name));

    rows.forEach(function(row){
        panel.append($("<div>").append($("<strong>").text(row[0] + ": "), document.createTextNode(row[1])));
    });
}

function showReport(data){
    $("#dogReport").show();
    makeFriendGraph(data.dog_nodes, data.dog_links);

    $("#noScores").toggle(!data.has_scores);
    $("#skillsChart").toggle(data.has_scores);
    if(data.has_scores){
        makeCommandsGraph(data.command_data);
    }
}

function openProfile(dogId){
    selectedDog = dogId;

    $(".addDogForm").hide();
    $("#dogReport").hide();
    $("#intakeData").text("Loading...");
    $("#dogProfile").show();

    $(".dogPicture").not("#plus").each(function(){
        $(this).stop(true).fadeTo("fast", $(this).data("dog") == dogId ? 1 : 0.33);
    });

    // skip an answer that arrives after another dog was picked
    function ifStillSelected(show){
        return function(data){
            if(selectedDog == dogId){
                show(data);
            }
        };
    }

    $.get("/getintakedata", {currentDogId: dogId}, ifStillSelected(function(results){
        showIntakeData(results);
        $("#dogProfile")[0].scrollIntoView({behavior: "smooth"});
    })).fail(ifStillSelected(requestFailed));

    $.get("/reports.json", {currentDogId: dogId}, ifStillSelected(showReport));
}

$(".dogPicture").on("click", function(){
    if(this.id == "plus"){
        closeProfile();
        $(".addDogForm").toggle();
        return;
    }

    var dogId = $(this).data("dog");

    if(dogId == selectedDog){
        closeProfile();
    } else {
        openProfile(dogId);
    }
});


function makeCommandsGraph(commandData){
    if(commandsChart){
        commandsChart.destroy();
    }

    var ticks = {fontSize: 14, fontFamily: "Raleway"};

    commandsChart = new Chart(document.getElementById("comChart"), {
        type: "bar",
        data: commandData,
        options: {
            legend: {display: false},
            scales: {
                yAxes: [{ticks: $.extend({min: 0, max: 5, stepSize: 1}, ticks)}],
                xAxes: [{ticks: ticks}]
            }
        }
    });
}


function makeFriendGraph(dogNodes, dogLinks){
    $("#friendGraph").empty();

    if(dogNodes.length < 2){
        $("#friendGraph").text("No playmates yet.");
        return;
    }

    var width = 600;
    var height = 400;
    var radius = 35;

    var svg = d3.select("#friendGraph")
        .append("svg")
        .attr("viewBox", "0 0 " + width + " " + height)
        .attr("width", "100%");

    var link = svg.selectAll(".link")
        .data(dogLinks)
        .enter()
        .append("line")
        .attr("class", "link");

    var node = svg.selectAll(".node")
        .data(dogNodes)
        .enter()
        .append("g")
        .attr("class", "node");

    node.append("circle").attr("r", radius).classed("graphCircle", true);

    node.append("text")
        .text(function(d){ return d.node; })
        .attr("text-anchor", "middle")
        .attr("dy", "0.35em")
        .classed("graphText", true);

    function draw(){
        dogNodes.forEach(function(d){
            d.x = Math.max(radius, Math.min(width - radius, d.x));
            d.y = Math.max(radius, Math.min(height - radius, d.y));
        });

        node.attr("transform", function(d){ return "translate(" + d.x + "," + d.y + ")"; });

        link.attr("x1", function(d){ return d.source.x; })
            .attr("y1", function(d){ return d.source.y; })
            .attr("x2", function(d){ return d.target.x; })
            .attr("y2", function(d){ return d.target.y; });
    }

    var force = d3.forceSimulation(dogNodes)
        .force("link", d3.forceLink(dogLinks).distance(140))
        .force("center", d3.forceCenter(width / 2, height / 2))
        .force("charge", d3.forceManyBody().strength(-400))
        .force("collide", d3.forceCollide(radius + 5))
        .stop();

    // work out the layout up front, so the graph shows up finished
    for(var i = 0; i < 300; i++){
        force.tick();
    }
    draw();
}


/////////// notes page: one pupdate form per dog

$(".dogNames").on("click", function(){
    var form = $("#dogForm" + $(this).data("dog"));
    var wasOpen = form.is(":visible");

    $(".dogForm").hide();
    form.toggle(!wasOpen);
});

$(".pupdateForm").on("submit", function(evt){
    evt.preventDefault();

    var form = $(this);
    var button = form.find(".pupdateButton").prop("disabled", true);
    var error = form.find(".pupdateError").text("");

    $.post("/dog/notes.json", form.serialize())
        .done(function(){
            $("#bone" + form.find("[name=dog-id]").val()).show();
            form[0].reset();
            $(".dogForm").hide();
        })
        .fail(function(xhr){
            var answer = xhr.responseJSON;
            error.text(answer && answer.error ? answer.error : "Sorry, that didn't save. Please try again.");
        })
        .always(function(){
            button.prop("disabled", false);
        });
});

});
