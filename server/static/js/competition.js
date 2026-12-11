"use strict";

const liveContainer = document.getElementById("competition-live");
const liveStatus = document.getElementById("competition-live-status");
const liveRows = document.getElementById("competition-live-rows");
const initialPendingCount = Number(liveContainer.dataset.pendingCount);
let pollTimer;

function appendCell(row, value) {
    const cell = document.createElement("td");
    cell.textContent = value ?? "—";
    row.appendChild(cell);
}

async function updateCompetitionLive() {
    try {
        const response = await fetch(liveContainer.dataset.liveUrl, {
            headers: { Accept: "application/json" },
            credentials: "same-origin",
        });
        if (!response.ok) {
            throw new Error(`Live scores request failed (${response.status})`);
        }

        const data = await response.json();
        if (!data.active) {
            liveStatus.textContent = "Le mode compétition a été désactivé.";
            window.clearInterval(pollTimer);
            return;
        }

        liveRows.replaceChildren();
        for (const program of data.programs) {
            const row = document.createElement("tr");
            appendCell(row, program.target_number);
            appendCell(
                row,
                program.shooter_name ||
                    (program.shooter_number
                        ? `Tireur #${program.shooter_number}`
                        : "Tireur inconnu"),
            );
            appendCell(row, program.weapon);
            appendCell(row, program.shots);
            appendCell(row, program.score);
            liveRows.appendChild(row);
        }
        if (data.pending_count > initialPendingCount) {
            const refreshLink = document.createElement("a");
            refreshLink.href = liveContainer.dataset.pageUrl;
            refreshLink.textContent = "Actualiser pour valider";
            liveStatus.replaceChildren(
                document.createTextNode(
                    "Un programme vient de se terminer. ",
                ),
                refreshLink,
                document.createTextNode("."),
            );
        } else {
            liveStatus.textContent = data.programs.length
                ? "Les scores sont actualisés automatiquement."
                : "Aucun programme en cours sur les cibles.";
        }
    } catch (error) {
        liveStatus.textContent = "Impossible d’actualiser les scores en direct.";
        console.error(error);
    }
}

updateCompetitionLive();
pollTimer = window.setInterval(updateCompetitionLive, 3000);
