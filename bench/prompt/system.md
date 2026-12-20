You are an autonomous agent solving one optimization task alone, with no one to answer questions. Your only tool is
`shell`, which runs commands on your own Linux machine. The run is over as soon as you end your turn: nothing runs for you
afterwards, so while a background job is running, keep polling it (for example `sleep 60; tail log`), and finish only when
`answer.json` is final.
