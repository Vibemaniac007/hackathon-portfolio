package io.praxispulse.api;

import io.praxispulse.api.model.Account;
import io.praxispulse.api.model.BlockRequest;
import io.praxispulse.api.model.CreateAccountRequest;
import io.praxispulse.api.model.CreatedAccount;

import jakarta.ws.rs.*;
import jakarta.ws.rs.core.Response;


import java.io.InputStream;
import java.util.Map;
import java.util.List;
import jakarta.validation.constraints.*;
import jakarta.validation.Valid;

/**
* Represents a collection of functions to interact with the API endpoints.
*/
@Path("/api/authority/accounts")
@jakarta.annotation.Generated(value = "org.openapitools.codegen.languages.JavaJAXRSSpecServerCodegen", comments = "Generator version: 7.28.0")
public interface AccountsApi {

    /**
     * 
     *
     * @param createAccountRequest 
     * @return Created; the password is shown only in this response
     * @return Invalid username, practice name or password
     */
    @POST
    @Consumes({ "application/json" })
    @Produces({ "application/json" })
    Response createAccount(@Valid @NotNull CreateAccountRequest createAccountRequest
);


    /**
     * 
     *
     * @return Accounts
     */
    @GET
    @Produces({ "application/json" })
    Response listAccounts();


    /**
     * 
     *
     * @param username 
     * @param blockRequest 
     * @return Changed
     * @return Unknown username
     */
    @POST
    @Path("/{username}/block")
    @Consumes({ "application/json" })
    Response setAccountBlocked(@PathParam("username") String username
,@Valid @NotNull BlockRequest blockRequest
);

}
