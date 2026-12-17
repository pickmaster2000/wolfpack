const boardZone = 'America/Chicago';
const boardClock = new Intl.DateTimeFormat('sv-SE', {
  timeZone: boardZone, year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});

function centralTip(value) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? boardClock.format(date).replace(' ', 'T') : '';
}

function shiftDay(day, offset) {
  const date = new Date(day + 'T12:00:00Z');
  date.setUTCDate(date.getUTCDate() + offset);
  return Number.isFinite(date.getTime()) ? date.toISOString().slice(0, 10) : '';
}

function coverMarket(odds, home, away) {
  const number = value => value == null || String(value).trim() === '' ? NaN : Number(value);
  const homeQuote = odds.pointSpread?.home?.close;
  const awayQuote = odds.pointSpread?.away?.close;
  const line = quote => /^(pk|even)$/i.test(quote?.line) ? 0 : number(quote?.line);
  const signed = line(homeQuote);
  const explicit = number(odds.homeTeamOdds?.spread);
  const raw = number(odds.spread);
  const favorite = odds.favorite?.team?.id ?? odds.favorite?.id;
  const prefix = String(odds.details || '').split(' ')[0];
  let spread = Number.isFinite(signed) ? signed : explicit;
  if (!Number.isFinite(spread) && Number.isFinite(raw)) {
    if (raw === 0 || odds.homeTeamOdds?.favorite === true || String(favorite) === String(home.id) || prefix === home.abbreviation) spread = -Math.abs(raw);
    else if (odds.awayTeamOdds?.favorite === true || String(favorite) === String(away.id) || prefix === away.abbreviation) spread = Math.abs(raw);
  }
  const implied = price => price <= -100 ? -price / (100 - price) : price >= 100 ? 100 / (100 + price) : NaN;
  const homeWeight = implied(number(homeQuote?.odds ?? odds.homeTeamOdds?.spreadOdds));
  const awayWeight = implied(number(awayQuote?.odds ?? odds.awayTeamOdds?.spreadOdds));
  const pairMatches = !Number.isFinite(line(awayQuote)) || line(awayQuote) === -spread;
  return {
    spread: Number.isFinite(spread) ? spread : null,
    homeChance: pairMatches && Number.isFinite(homeWeight + awayWeight) ? homeWeight / (homeWeight + awayWeight) : null
  };
}

function availability(teams, names) {
  if (!Array.isArray(teams)) return [];
  return teams.flatMap(group => {
    const team = names.get(String(group.team?.id));
    if (!team || !Array.isArray(group.injuries)) return [];
    return group.injuries.flatMap(report => {
      const player = report.athlete?.displayName;
      const status = report.status;
      return player && typeof status === 'string' && !/^(available|active|healthy)$/i.test(status)
        ? [team + ' · ' + player + ' · ' + status] : [];
    });
  });
}

function homeCourt(neutralSite, reliability) {
  return neutralSite === false ? 2.5 * (1 - reliability) + 3 * reliability : 0;
}

function centralToUtc(tip) {
  if (!tip) return null;
  for (const offset of [5, 6]) {
    const guess = new Date(Date.parse(tip + ':00Z') + offset * 3600000);
    if (centralTip(guess) === tip) return guess.toISOString();
  }
  return null;
}
