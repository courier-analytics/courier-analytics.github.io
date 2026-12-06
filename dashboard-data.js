// dashboard_feed_resilience_v1
/* This file reads public aggregates only. Authentication stays on the exporter. */
"use strict";
(function () {
  const shop = Number(document.getElementById("storeSelect").value);
  const initialDates = dates.map(d => "2026-" + d.slice(3, 5) + "-" + d.slice(0, 2));
  const historical = metrics.map(m => m.values.slice());
  const toolStart = {5818: "2026-10-23", 7745: "2026-10-25"};
  function hasManualValue(index, day) {
    const oldIndex = initialDates.indexOf(day);
    return oldIndex >= 0 && historical[index][oldIndex] !== null;
  }
  const status = document.getElementById("dataStatus");
  const refresh = document.getElementById("refreshData");
  let busy = false;
  let lastSuccess = "";
  let cachedSlots = [], cachedMedical = [];
  const metricIndexes = {slot_fill: 2, shift_marked: 1, planned_attendance: 3,
    planned_late: 4, unplanned_work: 5, planned_completion: 6, training: 8};
  const reasons = {
    training_source_unavailable: "Таблица обучения недоступна или не прошла проверку.",
    training_roster_names_missing: "В базе 1С не для всех курьеров получены ФИО для сверки обучения.",
    lateness_duration_missing: "Не удалось определить длительность опоздания для порога 15 минут.",
    zero_denominator: "Нет данных для знаменателя; это не 0%.",
    assigned_roster_not_verified: "Полный список закреплённых курьеров ещё не подтверждён.",
    active_base_incomplete: "Не удалось полностью получить расписание самого ДС за выбранный день и четыре предыдущих дня.",
    completion_history_incomplete: "Не удалось полностью проверить ночные смены предыдущих дней по правилу даты фактического завершения.",
    bookings_outside_verified_roster: "Есть записавшиеся вне подтверждённого списка курьеров; нужна сверка.",
    frozen_plan_missing: "Нет сохранённого плана на 23:59 накануне. Текущие записи не подменяют план.",
    planned_booking_missing_from_current_data: "Запись из сохранённого плана исчезла из текущих данных; нужна история изменений.",
    planned_slot_times_changed: "Время слота изменилось после фиксации плана; нужна сверка.",
    unknown_planned_shift_status: "У плановой записи неизвестный статус смены.",
    unknown_shift_status: "Не все фактические статусы смен распознаны.",
    shift_end_or_final_status_missing: "Не у всех плановых курьеров есть время окончания или окончательный статус смены."
  };

  function validate(payload) {
    if (!payload || payload.schema_version !== 1 || !Array.isArray(payload.records)) throw Error("format");
    const seen = new Set();
    return payload.records.filter(row => row && row.shop_id === shop).map(original => {
      const row = {...original};
      if (!row || ![5818, 7745, 4747, 8092, 8889, 9107].includes(row.shop_id) ||
          !/^\d{4}-\d{2}-\d{2}$/.test(row.date) ||
          !Number.isFinite(Date.parse(row.date)) || new Date(row.date).toISOString().slice(0, 10) !== row.date ||
          ![row.capacity, row.booked_places].every(n => Number.isSafeInteger(n) && n >= 0) ||
          !Number.isFinite(Date.parse(row.reported_at)) || row.source !== "slots_export") throw Error("format");
      const key = row.shop_id + ":" + row.date;
      if (seen.has(key)) throw Error("duplicate");
      seen.add(key);
      const expected = row.capacity ? row.booked_places / row.capacity * 100 : null;
      if ((!row.capacity && (row.booked_places || row.fill_percent !== null)) ||
          (row.capacity && (typeof row.fill_percent !== "number" || !Number.isFinite(row.fill_percent) || Math.abs(expected - row.fill_percent) > .011))) throw Error("counts");
      if (row.metrics !== undefined) {
        if (!row.metrics || typeof row.metrics !== "object" || Array.isArray(row.metrics)) throw Error("metrics");
        row.metrics = Object.fromEntries(Object.entries(row.metrics).filter(([key]) =>
          Object.prototype.hasOwnProperty.call(metricIndexes, key)));
        Object.entries(row.metrics).forEach(([key, metric]) => {
          if (!Object.prototype.hasOwnProperty.call(metricIndexes, key) || !metric ||
              (metric.reason !== null && (typeof metric.reason !== "string" || !/^[a-z0-9_]{1,120}$/.test(metric.reason)))) throw Error("metric");
          for (const count of [metric.numerator, metric.denominator]) {
            if (count !== null && (!Number.isSafeInteger(count) || count < 0)) throw Error("metric counts");
          }
          if (metric.value === null) {
            if (!metric.reason) throw Error("missing reason");
          } else if (metric.reason !== null || typeof metric.value !== "number" ||
                     !Number.isFinite(metric.value) || !metric.denominator ||
                     metric.numerator === null ||
                     Math.abs(metric.value - metric.numerator / metric.denominator * 100) > .011) throw Error("metric percentage");
        });
        if (row.metrics.slot_fill && (row.metrics.slot_fill.value !== row.fill_percent ||
            row.metrics.slot_fill.numerator !== row.booked_places || row.metrics.slot_fill.denominator !== row.capacity)) throw Error("fill mismatch");
      }
      return row;
    });
  }

  function validateMedical(payload) {
    if (!payload || payload.schema_version !== 1 || !Array.isArray(payload.records)) throw Error("medical format");
    const seen = new Set();
    return payload.records.map(row => {
      if (!row || ![5818, 7745, 8889, 9107].includes(row.shop_id) ||
          !/^2026-\d{2}-\d{2}$/.test(row.date) || !Number.isFinite(Date.parse(row.date)) ||
          new Date(row.date).toISOString().slice(0, 10) !== row.date ||
          row.source !== "powerbi_lmk" || row.basis !== "present_and_not_expired_lmk" ||
          ![row.numerator, row.denominator].every(n => Number.isSafeInteger(n) && n >= 0) ||
          !row.denominator || row.numerator > row.denominator ||
          typeof row.value !== "number" || !Number.isFinite(row.value) ||
          Math.abs(row.value - row.numerator / row.denominator * 100) > .0051 ||
          !Number.isFinite(Date.parse(row.reported_at))) throw Error("medical counts");
      const key = row.shop_id + ":" + row.date;
      if (seen.has(key)) throw Error("duplicate medical");
      seen.add(key);
      return row;
    });
  }

  function update(rows, medicalRows) {
    const medical = medicalRows.filter(r => r.shop_id === shop);
    const own = rows.filter(r => r.shop_id === shop);
    if (!own.length && !medical.length) {
      status.textContent = lastSuccess ? lastSuccess + " · Новый файл не содержит данных этой ДС; сохранён предыдущий отчёт." : "Для этой ДС новых выгрузок пока нет. Показана история.";
      return;
    }
    const days = Array.from(new Set(initialDates.concat(own.map(r => r.date), medical.map(r => r.date)))).sort();
    // The existing dashboard has one column per day/month; do not merge different years.
    if (days.some(d => !d.startsWith("2026-"))) throw Error("year");
    const indexes = new Map(days.map((day, i) => [day, i]));
    const next = metrics.map((metric, mi) => days.map(day => {
      const oldIndex = initialDates.indexOf(day);
      return oldIndex < 0 ? null : historical[mi][oldIndex];
    }));
    const imported = new Map();
    own.forEach(row => {
      if ((!row.metrics || row.metrics.slot_fill) && !hasManualValue(2, row.date)) {
        next[2][indexes.get(row.date)] = row.fill_percent === null ? null : String(row.fill_percent);
      }
      Object.entries(row.metrics || {}).forEach(([key, metric]) => {
        if (key !== "training" && !(key === "planned_completion" && ["slot_completion_arrived_by_actual_night_end_date","current_limited_arrived_site_10min_tolerance","frozen_plan_arrived_site_10min_tolerance"].includes(metric.basis)) && hasManualValue(metricIndexes[key], row.date)) return;
        if (key === "shift_marked" && row.date < (toolStart[shop] || row.date)) {
          next[1][indexes.get(row.date)] = null;
          return;
        }
        next[metricIndexes[key]][indexes.get(row.date)] = metric.value === null ? null : String(metric.value);
      });
      imported.set(indexes.get(row.date), row);
    });
    medical.forEach(row => {
      if (!hasManualValue(9, row.date)) next[9][indexes.get(row.date)] = String(row.value);
    });
    dates.splice(0, dates.length, ...days.map(d => d.slice(8) + "." + d.slice(5, 7)));
    metrics.forEach((metric, i) => { metric.values = next[i]; });
    render();
    document.querySelector("col.day-col").span = days.length;
    document.querySelector(".panel-note").textContent = (metrics.length-1) + " метрик · Дней: " + days.length + " · Цель";
    document.querySelector(".description").textContent = "Ежедневные показатели · " + dates[0] + "–" + dates[dates.length - 1] + ".2026";
    const rowsInTable = document.querySelectorAll("#metricsBody tr");
    const cells = rowsInTable[2].querySelectorAll("td");
    imported.forEach((row, i) => {
      if ((!row.metrics || row.metrics.slot_fill) && !hasManualValue(2, row.date)) {
        cells[i].title = row.capacity ? "Лимитированные слоты: занято " + row.booked_places + " из " + row.capacity + " мест. Один курьер может занимать несколько слотов." : "Нет данных о потребности: вместимость лимитированных слотов равна нулю.";
        cells[i].dataset.source = "slots_export";
        if (!row.metrics && window.metricDetails) window.metricDetails.attach(cells[i], {
          key: "slot_fill", name: metrics[2].name, shop, day: row.date,
          metric: {value: row.fill_percent, numerator: row.booked_places, denominator: row.capacity},
          explanation: cells[i].title, source: "API «Выходы курьеров»", reportedAt: row.reported_at
        });
      }
      Object.entries(row.metrics || {}).forEach(([key, metric]) => {
        const cell = rowsInTable[metricIndexes[key]].querySelectorAll("td")[i];
        if (key !== "training" && !(key === "planned_completion" && ["slot_completion_arrived_by_actual_night_end_date","current_limited_arrived_site_10min_tolerance","frozen_plan_arrived_site_10min_tolerance"].includes(metric.basis)) && hasManualValue(metricIndexes[key], row.date)) {
          cell.title = "Сохранено ранее внесённое вручную значение.";
          cell.dataset.source = "manual";
          return;
        }
        if (key === "shift_marked" && row.date < (toolStart[shop] || row.date)) {
          cell.title = "До перехода ДС на инструмент «Выходы курьеров»: записи в расписании не подтверждают проставление смены в МП.";
          cell.dataset.source = "unavailable";
          return;
        }
        const basis = {
          training: " курьеров активной базы 1С с подтверждённой записью об обучении к выбранной дате. Сверка по полному ФИО; повторные записи учитываются один раз.",
          slot_fill: " мест. Один курьер может занимать несколько слотов.",
          shift_marked: metric.basis === "onec_connected_auto_velo_employment_3_5" ?
            " подключённых курьеров базы 1С типов Авто/Вело с типом занятости 3 или 5, записавшихся в слот ДС или его кластера. Наличие записи не подтверждает фактический выход." : metric.basis === "onec_accessible_nonmobile_unique_couriers" ?
            " курьеров базы 1С с доступом к ДС, без мобильных авто-/велокурьеров и тестировщиков, имеющих запись в слоте ДС или его кластера. Запись не подтверждает самостоятельное проставление смены или фактический выход." : metric.basis === "direct_shop_scheduled_unique_5d_including_day" ?
            " уникальных курьеров активной базы, записавшихся на выбранный день в ДС или его кластеры. База — расписание самого ДС за этот день и четыре предыдущих. Наличие записи не подтверждает фактический выход." :
            " уникальных курьеров из закреплённых за ДС.",
          planned_attendance: " курьеров из зафиксированного накануне плана.",
          planned_late: " курьеров, опоздавших на 15 минут и более среди вышедших по плану.",
          unplanned_work: metric.basis === "worked_without_frozen_plan_unique_couriers" ?
            " фактически вышедших уникальных курьеров. В числителе — отсутствующие в плане на 23:59 накануне, независимо от типа слота." :
            " вышедших курьеров: ручной выход без записи в зафиксированном плане.",
          planned_completion: " курьеров, завершивших все плановые смены. Допуск окончания — 10 минут, как на исходном сайте."
        };
        if (metric.basis === "current_limited_bookings_unique_couriers") {
          basis.planned_attendance = " уникальных записавшихся в лимитированные слоты, имеющих статус «вышел», «раньше» или «опоздал». Текущий список записей; план накануне не подтверждён. «Ожидается» пока не считается выходом, день может быть не завершён.";
          basis.planned_late = " вышедших уникальных курьеров лимитированных слотов с хотя бы одним опозданием на 15 минут и более. По текущим карточкам слотов; план накануне не подтверждён.";
        }
        if (metric.basis === "current_limited_all_shifts_site_10min_tolerance") {
          basis.planned_completion = " уникальных записавшихся курьеров, завершивших все свои лимитированные слоты. Сравнивается фактический уход с окончанием слота, допуск — 10 минут. По текущим карточкам; план накануне не подтверждён. Неявка считается незавершением.";
        }
        if (metric.basis === "slot_completion_by_actual_night_end_date") {
          basis.planned_completion = " уникальных курьеров, завершивших все учитываемые лимитированные слоты. Ночная смена относится к дате фактического ухода по Москве; открытая ночная смена пока не включается. Дневная — к дате слота. Допуск окончания — 10 минут. Даты других метрик не меняются.";
        }
        if (["slot_completion_arrived_by_actual_night_end_date","current_limited_arrived_site_10min_tolerance","frozen_plan_arrived_site_10min_tolerance"].includes(metric.basis)) {
          basis.planned_completion = " фактически вышедших курьеров, завершивших все учитываемые смены. Невышедшие и ожидающиеся не входят в знаменатель. Допуск окончания — 10 минут. Ночные смены относятся к дате фактического ухода по Москве.";
        }
        cell.title = metric.value === null ? (reasons[metric.reason] || "Источник не предоставил подтверждённое значение.") :
          (key === "training" ? "По таблице обучения и базе 1С: " : "По данным сайта: ") + metric.numerator + " из " + metric.denominator + basis[key];
        if (metric.stale_reason) {
          cell.title = "Последний подтверждённый расчёт от " + new Date(metric.last_success_at).toLocaleString("ru-RU", {timeZone:"Europe/Moscow"}) + " МСК. Сейчас обновление недоступно: " + (reasons[metric.stale_reason] || "Источник временно недоступен.") + " " + cell.title;
          const value=cell.querySelector('.cell');
          if(value){value.textContent+=' ⟳';value.style.outline='2px dashed #c58a17';value.style.outlineOffset='2px';}
        }
        cell.dataset.source = key === "training" ? "training_sheet" : "slots_export";
        if (window.metricDetails) window.metricDetails.attach(cell, {
          key, name: metrics[metricIndexes[key]].name, shop, day: row.date,
          metric, explanation: metric.value === null ? (reasons[metric.reason] || "Источник не предоставил подтверждённое значение.") + " " + basis[key] : cell.title,
          source: key === "training" ? "Таблица обучения и база 1С" : key === "shift_marked" && ["onec_accessible_nonmobile_unique_couriers","onec_connected_auto_velo_employment_3_5"].includes(metric.basis) ? "База 1С и API «Выходы курьеров»" : "API «Выходы курьеров»",
          reportedAt: metric.last_success_at || row.reported_at
        });
      });
    });
    medical.forEach(row => {
      const cell = rowsInTable[9].querySelectorAll("td")[indexes.get(row.date)];
      const manual = hasManualValue(9, row.date);
      cell.dataset.source = manual ? "manual" : "powerbi_lmk";
      cell.title = manual ? "Сохранено ранее внесённое вручную значение." :
        "По данным Power BI: действующая ЛМК у " + row.numerator + " из " + row.denominator +
        " курьеров. Просроченные исключены. Получено " + new Date(row.reported_at).toLocaleString("ru-RU", {timeZone: "Europe/Moscow"}) +
        " МСК. Дата обновления модели источником не подтверждена.";
      if (!manual && window.metricDetails) window.metricDetails.attach(cell, {
        key: "medical", name: metrics[9].name, shop, day: row.date,
        metric: row, explanation: cell.title, source: "Power BI · медицинские книжки",
        reportedAt: row.reported_at
      });
    });
    const latest = own.slice().sort((a, b) => a.date.localeCompare(b.date)).pop() || medical.slice().sort((a, b) => a.date.localeCompare(b.date)).pop();
    const time = new Intl.DateTimeFormat("ru-RU", {timeZone: "Europe/Moscow", dateStyle: "short", timeStyle: "short"}).format(new Date(latest.reported_at));
    const ready = latest.metrics ? Object.values(latest.metrics).filter(metric => metric.value !== null).length : (latest.fill_percent === null ? 0 : 1);
    lastSuccess = "Выгрузка за " + latest.date.slice(8) + "." + latest.date.slice(5, 7) + "." + latest.date.slice(0, 4) + " · Сформирована " + time + " МСК. Рассчитано автоматических показателей: " + ready + " из " + (latest.metrics ? Object.keys(latest.metrics).length : 6) + ". Причины прочерков — в подсказках ячеек.";
    const staleCount=Object.values(latest.metrics || {}).filter(metric=>metric.stale_reason).length;
    if(staleCount)lastSuccess+=" Последние подтверждённые значения отмечены ⟳: "+staleCount+". Время и причина задержки — по нажатию на показатель.";
    if (medical.length) {
      const latestMedical = medical.slice().sort((a, b) => a.date.localeCompare(b.date)).pop();
      lastSuccess += " ЛМК: " + latestMedical.value.toLocaleString("ru-RU") + "% за " + latestMedical.date.slice(8) + "." + latestMedical.date.slice(5, 7) + ".";
    }
    status.textContent = lastSuccess;
    if (!status.dataset.positioned) {
      const viewport = document.querySelector(".table-scroll");
      viewport.scrollLeft = viewport.scrollWidth;
      status.dataset.positioned = "true";
    }
  }

  async function load() {
    if (busy) return;
    busy = true;
    refresh.disabled = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const results = await Promise.allSettled([
        (async () => {
          const response = await fetch("data/dashboard.json", {cache: "no-store", signal: controller.signal});
          if (!response.ok) throw Error("http");
          cachedSlots = validate(await response.json());
        })(),
        (async () => {
          const response = await fetch("data/medical-books.json", {cache: "no-store", signal: controller.signal});
          if (!response.ok) throw Error("http");
          cachedMedical = validateMedical(await response.json());
        })()
      ]);
      if (!cachedSlots.length && !cachedMedical.length) throw Error("no feeds");
      update(cachedSlots, cachedMedical);
      if (results.some(result => result.status === "rejected")) status.textContent += " Часть источников не обновилась; сохранены последние доступные данные.";
    } catch (_) {
      status.textContent = lastSuccess ? lastSuccess + " · Новую выгрузку загрузить не удалось; сохранены последние данные." : "Новую выгрузку загрузить не удалось. Показаны исторические данные.";
    } finally {
      clearTimeout(timer);
      busy = false;
      refresh.disabled = false;
    }
  }
  refresh.addEventListener("click", load);
  load();
  setInterval(() => { if (!document.hidden) load(); }, 60000);
}());
