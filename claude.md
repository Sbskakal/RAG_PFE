### project overview

we want to make a project : a RAG system for reasearch papers made in our university

### project constitues

# database

user :{
id
name
role
email
password
}
history :{
id
titre
creation_date
user_id
}
messages :{
id
id_history
date_creation
message : string
meta_data: id_citation
}
citation {
id
document1 ( name )
filier
encadrant
page
}

# frontend

it should be a logging page with email and password

the front end should be constitued of
a chat-bar , section on top of it that shows all previous messages in the history
a side bar that enable navigation of histories of the user
and depending on the role of the user if it is an admin :
it should apear a parameter button that allow him to go to a section where he can do a CRUD to the users and CRUD to pdf files and research papers ( of course he can see all users and search for them and the the CRUD and also the same to the documents)

# backend

we should have these endpoint
/chat which pass the message of the user to the retreival phase and then to the llm and response back and save the response in the curent history
/login which allow the user to enter to his accound
/messages GET which sent to the use the messages of an history so the user can continue on it
/history DEL which allow the user to delete history
/history update which allow the user to update the name of an history
/history GET which load all histories
and the same with CRUD of messages ( the messages follow the logic of human then ai then human ... ) so if a user update it message it delete all the next messages
CRUD to the user ( this is alocated to only the admin)
/add which allow the admin to add a pdf

### how we gonna work this project

1 you gonna create these tables in a database in this database( which is already running )
docker rm -f my-postgres
docker run -d `  --name my-postgres`
-e POSTGRES_PASSWORD=123 `  -p 5432:5432`
-v "C:\Users\Nitro5\Desktop\project\bd:/var/lib/postgresql" `
pgvector/pgvector:pg18
docker exec -it my-postgres psql -U postgres
then fill it with examples

and then you gonna make me a python file , and import fastapi and make all the endpoint we need ( what i putted on top are not all ) and leave all functions empty and in any one of them a comment that shows what it should do

then make an interface for login and for user
and put that paramter button on top and put a cursor block if the role is not admin
and a page that apear after clicking on it for the admin to see and the what he can do

do these at firste and then i will tell you what next
