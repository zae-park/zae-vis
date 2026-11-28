// Loaded before every test file (`node --test --import`): the assertions read the Korean text,
// whatever the runner's OS language is. Tests of English output use runWithLocale("en", …).
process.env.ZAEVIS_LOCALE ??= "ko";
