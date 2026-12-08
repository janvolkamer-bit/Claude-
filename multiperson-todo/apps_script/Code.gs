/**
 * Multiperson ToDo – Google Apps Script Backend
 *
 * Das Google Sheet ist die einzige Datenquelle. Dieses Skript
 *  1. stellt einen kleinen JSON-Endpunkt bereit (Web-App), über den die
 *     Laptop-App Aufgaben liest und schreibt (geschützt durch einen geheimen Schlüssel),
 *  2. stempelt Änderungen, die direkt im Sheet (z.B. am Handy) gemacht werden,
 *     mit Zeit, Person und – bei neuen Zeilen – einer ID.
 *
 * Einrichtung: siehe README.md, Abschnitt "Google Sheet einrichten".
 */

const SHEET_NAME = 'Aufgaben';
const HEADERS = ['ID', 'Titel', 'Person', 'Fällig', 'Erledigt', 'Notiz', 'Geändert am', 'Geändert von', 'Gelöscht'];
const COL = {}; HEADERS.forEach(function (h, i) { COL[h] = i; });

// Felder, wie die Laptop-App sie nennt -> Spaltenname im Sheet
const FIELD_TO_HEADER = {
  titel: 'Titel',
  person: 'Person',
  faellig: 'Fällig',
  erledigt: 'Erledigt',
  notiz: 'Notiz',
  geloescht: 'Gelöscht'
};

/** Einmal von Hand ausführen: legt das Blatt an und erzeugt den geheimen Schlüssel. */
function setup() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) sheet = ss.insertSheet(SHEET_NAME);
  sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
  sheet.setFrozenRows(1);
  const rows = Math.max(sheet.getMaxRows() - 1, 1);
  const checkbox = SpreadsheetApp.newDataValidation().requireCheckbox().build();
  sheet.getRange(2, COL['Erledigt'] + 1, rows, 1).setDataValidation(checkbox);
  sheet.getRange(2, COL['Gelöscht'] + 1, rows, 1).setDataValidation(checkbox);
  sheet.getRange(2, COL['Fällig'] + 1, rows, 1).setNumberFormat('yyyy-mm-dd');
  sheet.getRange(2, COL['Geändert am'] + 1, rows, 1).setNumberFormat('yyyy-mm-dd hh:mm:ss');
  sheet.setColumnWidth(COL['Titel'] + 1, 280);

  const props = PropertiesService.getScriptProperties();
  let secret = props.getProperty('SECRET');
  if (!secret) {
    secret = Utilities.getUuid().replace(/-/g, '');
    props.setProperty('SECRET', secret);
  }
  Logger.log('Geheimer Schlüssel für config.json: ' + secret);
}

// ---------------------------------------------------------------- Web-App

function doGet(e) {
  return handle_(e.parameter || {}, null);
}

function doPost(e) {
  let body = {};
  try { body = JSON.parse(e.postData.contents); } catch (err) { return json_({ ok: false, error: 'invalid_json' }); }
  return handle_(e.parameter || {}, body);
}

function handle_(params, body) {
  const secret = (body && body.secret) || params.secret;
  const expected = PropertiesService.getScriptProperties().getProperty('SECRET');
  if (!expected || secret !== expected) return json_({ ok: false, error: 'unauthorized' });

  const action = (body && body.action) || params.action || 'list';
  if (action === 'list') return json_({ ok: true, tasks: readAll_() });
  if (action === 'push') {
    const lock = LockService.getScriptLock();
    lock.waitLock(20000);
    try {
      const results = (body.changes || []).map(applyChange_);
      SpreadsheetApp.flush();
      return json_({ ok: true, results: results, tasks: readAll_() });
    } finally {
      lock.releaseLock();
    }
  }
  return json_({ ok: false, error: 'unknown_action' });
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

// ---------------------------------------------------------------- Daten

function sheet_() {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(SHEET_NAME);
  if (!sheet) throw new Error('Blatt "' + SHEET_NAME + '" fehlt – bitte setup() ausführen.');
  return sheet;
}

function newId_() {
  return Utilities.getUuid().replace(/-/g, '').slice(0, 12);
}

function toIso_(v) {
  if (v instanceof Date) return v.toISOString();
  return v ? String(v) : '';
}

function toDay_(v) {
  if (v instanceof Date) return Utilities.formatDate(v, Session.getScriptTimeZone(), 'yyyy-MM-dd');
  return v ? String(v) : '';
}

function toBool_(v) {
  return v === true || v === 'TRUE' || v === 'true' || v === 1 || v === 'x';
}

/** Liest alle Aufgaben. Zeilen ohne ID (z.B. eingefügt) bekommen hier eine. */
function readAll_() {
  const sheet = sheet_();
  const last = sheet.getLastRow();
  if (last < 2) return [];
  const range = sheet.getRange(2, 1, last - 1, HEADERS.length);
  const values = range.getValues();
  const tasks = [];
  let changed = false;
  values.forEach(function (r) {
    if (!String(r[COL['Titel']]).trim() && !r[COL['ID']]) return; // leere Zeile
    if (!r[COL['ID']]) {
      r[COL['ID']] = newId_();
      if (!r[COL['Geändert am']]) r[COL['Geändert am']] = new Date();
      changed = true;
    }
    tasks.push({
      id: String(r[COL['ID']]),
      titel: String(r[COL['Titel']]),
      person: String(r[COL['Person']]),
      faellig: toDay_(r[COL['Fällig']]),
      erledigt: toBool_(r[COL['Erledigt']]),
      notiz: String(r[COL['Notiz']]),
      geaendert_am: toIso_(r[COL['Geändert am']]),
      geaendert_von: String(r[COL['Geändert von']]),
      geloescht: toBool_(r[COL['Gelöscht']])
    });
  });
  if (changed) range.setValues(values);
  return tasks;
}

/**
 * Wendet eine Änderung der Laptop-App an.
 * change = { id, fields: {titel, person, ...}, geaendert_am: ISO, geaendert_von }
 * Regel: Ist die Zeile im Sheet neuer als die Änderung, bleibt das Sheet (neuere Änderung gewinnt).
 */
function applyChange_(change) {
  const sheet = sheet_();
  const last = sheet.getLastRow();
  const changeTime = new Date(change.geaendert_am || new Date());
  let rowIndex = -1;
  let row = null;
  if (last >= 2) {
    const ids = sheet.getRange(2, COL['ID'] + 1, last - 1, 1).getValues();
    for (let i = 0; i < ids.length; i++) {
      if (String(ids[i][0]) === String(change.id)) { rowIndex = i + 2; break; }
    }
  }
  if (rowIndex > 0) {
    row = sheet.getRange(rowIndex, 1, 1, HEADERS.length).getValues()[0];
    const rowTime = row[COL['Geändert am']] ? new Date(row[COL['Geändert am']]) : new Date(0);
    if (rowTime.getTime() > changeTime.getTime()) {
      return { id: change.id, status: 'sheet_neuer' };
    }
  } else {
    row = HEADERS.map(function () { return ''; });
    row[COL['ID']] = change.id;
    row[COL['Erledigt']] = false;
    row[COL['Gelöscht']] = false;
  }
  const fields = change.fields || {};
  Object.keys(FIELD_TO_HEADER).forEach(function (f) {
    if (!(f in fields)) return;
    let v = fields[f];
    if (f === 'erledigt' || f === 'geloescht') v = !!v;
    row[COL[FIELD_TO_HEADER[f]]] = v;
  });
  row[COL['Geändert am']] = changeTime;
  row[COL['Geändert von']] = change.geaendert_von || 'Laptop';
  if (rowIndex > 0) {
    sheet.getRange(rowIndex, 1, 1, HEADERS.length).setValues([row]);
  } else {
    sheet.appendRow(row);
    const newRow = sheet.getLastRow();
    const checkbox = SpreadsheetApp.newDataValidation().requireCheckbox().build();
    sheet.getRange(newRow, COL['Erledigt'] + 1).setDataValidation(checkbox);
    sheet.getRange(newRow, COL['Gelöscht'] + 1).setDataValidation(checkbox);
  }
  return { id: change.id, status: 'ok' };
}

// ---------------------------------------------------------------- Handy / direkte Bearbeitung

/** Läuft automatisch bei jeder Bearbeitung im Sheet (auch in der Sheets-App am Handy). */
function onEdit(e) {
  const range = e.range;
  const sheet = range.getSheet();
  if (sheet.getName() !== SHEET_NAME) return;
  const firstRow = Math.max(range.getRow(), 2);
  const lastRow = range.getLastRow();
  if (lastRow < firstRow) return;
  // Bearbeitungen nur an den Stempel-Spalten ignorieren
  const firstCol = range.getColumn(), lastCol = range.getLastColumn();
  if (firstCol > COL['ID'] + 1 && firstCol >= COL['Geändert am'] + 1 && lastCol <= COL['Geändert von'] + 1) return;

  let who = 'Sheet';
  try { who = (e.user && e.user.getEmail()) || Session.getActiveUser().getEmail() || 'Sheet'; } catch (err) {}
  const n = lastRow - firstRow + 1;
  const block = sheet.getRange(firstRow, 1, n, HEADERS.length);
  const values = block.getValues();
  const now = new Date();
  values.forEach(function (r) {
    const empty = r.every(function (v) { return v === '' || v === false; });
    if (empty) return;
    if (!r[COL['ID']]) r[COL['ID']] = newId_();
    r[COL['Geändert am']] = now;
    r[COL['Geändert von']] = who;
  });
  // Nur ID und Stempel zurückschreiben, damit nichts anderes überschrieben wird
  sheet.getRange(firstRow, COL['ID'] + 1, n, 1).setValues(values.map(function (r) { return [r[COL['ID']]]; }));
  sheet.getRange(firstRow, COL['Geändert am'] + 1, n, 2)
    .setValues(values.map(function (r) { return [r[COL['Geändert am']], r[COL['Geändert von']]]; }));
}
