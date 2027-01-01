from statfit import daily, definitions, exercise_list, sheets_writer, splits

if __name__ == "__main__":
    sheet = sheets_writer.connect_sheet()
    n = daily.build_daily(sheet)
    print(f"Built Daily tab: {n} rows.")
    n = daily.build_weekly(sheet)
    print(f"Built Weekly tab: {n} rows.")
    n = splits.fill_treadmill_elevation(sheet)
    print(f"Filled treadmill elevation from Planned: {n} runs.")
    n = exercise_list.build_exercises(sheet)
    print(f"Exercises tab: {n} names.")
    n = definitions.build_definitions(sheet)
    print(f"Definitions tab: {n} rows.")
