import multiprocessing
if __name__ == "__main__":
    multiprocessing.freeze_support()
    from bankconv.app import main
    main()
